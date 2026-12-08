import json
import os
from pathlib import Path
import sys
import wave


def main():
    import onnxruntime as ort
    from piper import PiperConfig, PiperVoice

    model = Path(sys.argv[1])
    config = PiperConfig.from_dict(json.loads(Path(f'{model}.json').read_text(encoding='utf-8')))
    options = ort.SessionOptions()
    # Keep the warm worker from spinning on every core while chat or audio is active.
    options.intra_op_num_threads = min(8, max(1, (os.cpu_count() or 1) // 2))
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    session = ort.InferenceSession(str(model), sess_options=options, providers=['CPUExecutionProvider'])
    voice = PiperVoice(config=config, session=session)
    for request in sys.stdin.buffer:
        text, output = json.loads(request)
        with wave.open(str(Path(output)), 'wb') as wav:
            voice.synthesize_wav(text, wav)
        sys.stdout.buffer.write(b'1')
        sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()
