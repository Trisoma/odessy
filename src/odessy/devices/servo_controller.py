"""Pi-local calibration, replay ledger and serialized finite servo sequences."""
from __future__ import annotations

import hashlib
import os
import sys
import json
import sqlite3
import subprocess
import time
from contextlib import closing, contextmanager
from pathlib import Path

try:
    from .servo_plan import plan_gesture, plan_sequence, validate_config
except ImportError:
    from servo_plan import plan_gesture, plan_sequence, validate_config


class PigsDriver:
    def begin(self, lock_fd, duration):
        import select
        self.guard = subprocess.Popen([sys.executable, str(Path(__file__).resolve()),
            '--watchdog', str(duration + 5), str(lock_fd)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
            pass_fds=(lock_fd,))
        if not select.select([self.guard.stdout], [], [], 3)[0] or self.guard.stdout.readline() != b'guard-ready\n':
            self.guard.stdin.close()
            self.guard.wait(timeout=5)
            raise RuntimeError('Independent PWM watchdog did not become ready')

    def finish(self):
        guard = getattr(self, 'guard', None)
        if guard is not None:
            guard.stdin.close()
            code = guard.wait(timeout=6)
            guard.stdout.close()
            self.guard = None
            if code:
                raise RuntimeError('Independent PWM shutdown was not confirmed')

    def set(self, pin, pulse):
        guard = getattr(self, 'guard', None)
        if pulse and (guard is None or guard.poll() is not None):
            raise RuntimeError('Independent PWM watchdog is unavailable')
        result = subprocess.run(["pigs", "s", str(pin), str(pulse)], capture_output=True,
                                timeout=2, check=False)
        if result.returncode:
            raise RuntimeError("pigpio did not acknowledge the pulse")

    def off(self):
        errors = []
        for pin in (17, 22):
            try:
                self.set(pin, 0)
            except Exception as error:
                errors.append(error)
        if errors:
            raise RuntimeError("PWM shutdown was not confirmed") from errors[0]


class ServoController:
    def __init__(self, directory, *, driver=None, sleep=time.sleep, boot_id=None):
        self.directory = Path(directory)
        self.driver = driver or PigsDriver()
        self.sleep = sleep
        self.boot_id = boot_id or Path('/proc/sys/kernel/random/boot_id').read_text(encoding='utf-8').strip()

    @contextmanager
    def locked(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.directory / 'servo.lock').open('a') as lock:
            try:
                if __import__('os').name == 'nt':
                    import msvcrt
                    lock.write('0')
                    lock.flush()
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, OSError):
                raise ValueError('The mount is busy; nothing moved') from None
            self.lock_fd = lock.fileno()
            with closing(sqlite3.connect(self.directory / 'servo.sqlite')) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, value TEXT)')
                db.execute('CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, value TEXT)')
                yield db

    def config(self):
        config = validate_config(json.loads((self.directory / 'servo-config.json').read_text(encoding='utf-8')))
        digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        return config, digest

    def reference(self, position, *, supervised=False):
        if not supervised:
            raise ValueError('Operator supervision is required')
        with self.locked() as db:
            config, digest = self.config()
            for name in ('pan', 'tilt'):
                axis = config['axes'][name]
                if type(position.get(name)) is not int or not axis['minimum'] <= position[name] <= axis['maximum']:
                    raise ValueError('Reference is outside calibrated travel')
            state = {'position': dict(position), 'reference': dict(position), 'known': True,
                     'config': digest, 'boot': self.boot_id,
                     'position_kind': 'commanded, not measured', 'supervised': True}
            db.execute('INSERT OR REPLACE INTO state VALUES (1, ?)', (json.dumps(state),))
            db.commit()
            return state

    def run(self, operation_id, moves, cancelled, disconnected=lambda: False, deadline=None):
        return self._run(operation_id, moves, None, cancelled, disconnected, deadline)

    def gesture(self, operation_id, arguments, cancelled, disconnected=lambda: False, deadline=None):
        return self._run(operation_id, None, arguments, cancelled, disconnected, deadline)

    def _run(self, operation_id, moves, gesture, cancelled, disconnected, deadline):
        with self.locked() as db:
            if db.execute('SELECT 1 FROM operations WHERE id=?', (operation_id,)).fetchone():
                raise ValueError('Duplicate operation ID; never replayed')
            config, digest = self.config()
            row = db.execute('SELECT value FROM state WHERE id=1').fetchone()
            state = json.loads(row[0]) if row else {}
            if not state.get('known') or state.get('boot') != self.boot_id or state.get('config') != digest:
                raise ValueError('Position is unknown; establish a supervised reference')
            checkpoints = ()
            if gesture is None:
                plan = plan_sequence(config, state['position'], moves)
            else:
                plan, checkpoints = plan_gesture(config, state['position'], state.get('reference'), gesture)
            if deadline is not None and time.time() + len(plan) * config['step_seconds'] >= deadline:
                raise ValueError('Insufficient deadline for the whole sequence')
            position = dict(state['position'])
            state['known'] = False
            db.execute('INSERT INTO operations VALUES (?, ?)', (operation_id, json.dumps({'outcome': 'running'})))
            db.execute('UPDATE state SET value=? WHERE id=1', (json.dumps(state),))
            db.commit()
            completed, directions, outcome, shutdown = 0, [], 'completed', False
            try:
                if hasattr(self.driver, 'begin'):
                    self.driver.begin(self.lock_fd, config['max_duration'])
                started = time.monotonic()
                for direction, name, pin, pulse in plan:
                    if cancelled() or disconnected():
                        outcome = 'cancelled' if not disconnected() else 'failed'
                        break
                    if time.monotonic() - started >= config['max_duration'] or (deadline is not None and time.time() >= deadline):
                        raise RuntimeError('Motion deadline expired')
                    self.driver.set(pin, pulse)
                    self.sleep(config['step_seconds'])
                    position[name] = pulse
                    completed += 1
                    directions.append(direction)
            except BaseException:
                outcome = 'failed'
            finally:
                try:
                    self.driver.off()
                    if hasattr(self.driver, 'finish'):
                        self.driver.finish()
                    shutdown = True
                except Exception:
                    outcome = 'failed'
                    if hasattr(self.driver, 'finish'):
                        try:
                            self.driver.finish()
                        except Exception:
                            pass
            known = shutdown and outcome in ('completed', 'cancelled') and not disconnected()
            result = {'completed_steps': completed, 'directions': directions, 'position': position,
                      'position_kind': 'commanded, not measured', 'position_known': known,
                      'pwm_off_confirmed': shutdown, 'simulated': False}
            if gesture is not None:
                result.update(gesture=gesture['gesture'], repeats=gesture['repeats'],
                              completed_repeats=sum(step <= completed for step in checkpoints))
            state.update(position=position, known=known)
            db.execute('UPDATE state SET value=? WHERE id=1', (json.dumps(state),))
            db.execute('UPDATE operations SET value=? WHERE id=?',
                       (json.dumps({'outcome': outcome, 'result': result}), operation_id))
            db.commit()
            return outcome, result

class InputControl:
    def __init__(self, stream, operation_id):
        import signal
        self.stream, self.operation_id = stream, operation_id
        self.cancel, self.lost, self.buffer = False, False, b''
        def terminate(*_):
            self.lost = True
        for number in (signal.SIGTERM, signal.SIGINT):
            signal.signal(number, terminate)
        if hasattr(signal, 'SIGHUP'):
            signal.signal(signal.SIGHUP, terminate)

    def poll(self):
        import os
        import select
        if self.cancel or self.lost:
            return
        if select.select([self.stream], [], [], 0)[0]:
            data = os.read(self.stream.fileno(), 256)
            if not data:
                self.lost = True
                return
            self.buffer += data
            if len(self.buffer) > 256:
                self.lost = True
            elif b'\n' in self.buffer:
                try:
                    self.cancel = json.loads(self.buffer) == {'cancel': self.operation_id}
                    self.lost = not self.cancel
                except (ValueError, TypeError):
                    self.lost = True

    def cancelled(self):
        self.poll()
        return self.cancel

    def disconnected(self):
        self.poll()
        return self.lost


def reference_cli(arguments, directory):
    import argparse
    parser = argparse.ArgumentParser(description='Record a supervised, already established pulse reference; no pins are driven.')
    parser.add_argument('--reference', nargs=2, type=int, metavar=('PAN_US', 'TILT_US'), required=True)
    parser.add_argument('--confirm-supervised', action='store_true', required=True)
    args = parser.parse_args(arguments)
    state = ServoController(directory).reference(dict(zip(('pan', 'tilt'), args.reference)),
                                                 supervised=args.confirm_supervised)
    print(json.dumps(state))
    return 0


def watchdog(seconds, lock_fd):
    import select
    # The inherited flock stays held after owner death until PWM shutdown finishes.
    os.fstat(lock_fd)
    print('guard-ready', flush=True)
    select.select([sys.stdin], [], [], seconds)
    try:
        PigsDriver().off()
        return 0
    except Exception:
        return 2


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--watchdog':
        raise SystemExit(watchdog(float(sys.argv[2]), int(sys.argv[3])))
    raise SystemExit('Use the versioned controller entry point')
