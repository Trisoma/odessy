// Command fakeworker is a local stand-in for the Rust telemetry worker. It is
// used only by tests in this module and never shipped.
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"time"

	"github.com/odessy/odessy/services/monitoring/internal/protocol"
)

func main() {
	if len(os.Args) != 3 || os.Args[1] != "telemetry" || os.Args[2] != "worker" {
		fmt.Fprintln(os.Stderr, "fakeworker: expected telemetry worker")
		os.Exit(2)
	}
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 4096), protocol.MaxWorkerFrameBytes)
	out := jsonEncoder()
	for scanner.Scan() {
		line := scanner.Bytes()
		if os.Getenv("FAKEWORKER_GARBAGE_FIRST") == "1" {
			fmt.Fprintln(os.Stdout, "this is not json")
			os.Unsetenv("FAKEWORKER_GARBAGE_FIRST")
		}
		var req protocol.WorkerRequest
		if err := json.Unmarshal(line, &req); err != nil {
			continue
		}
		if delay := os.Getenv("FAKEWORKER_DELAY_MS"); delay != "" {
			if ms, err := strconv.Atoi(delay); err == nil {
				time.Sleep(time.Duration(ms) * time.Millisecond)
			}
		}
		resp := protocol.WorkerResponse{SchemaVersion: protocol.SchemaVersion, ID: req.ID, OK: true}
		result, err := handle(req)
		if err != nil {
			resp.OK = false
			resp.Error = &protocol.WorkerError{Code: "worker_error", Message: err.Error()}
		} else {
			raw, marshalErr := json.Marshal(result)
			if marshalErr != nil {
				resp.OK = false
				resp.Error = &protocol.WorkerError{Code: "encode_error", Message: "encode failed"}
			} else {
				resp.Result = raw
			}
		}
		out(resp)
	}
}

func jsonEncoder() func(protocol.WorkerResponse) {
	enc := json.NewEncoder(os.Stdout)
	return func(resp protocol.WorkerResponse) { _ = enc.Encode(resp) }
}

func handle(req protocol.WorkerRequest) (any, error) {
	now := time.Now().UTC()
	if os.Getenv("FAKEWORKER_DASHBOARD") == "1" {
		return dashboard(req, now)
	}
	switch req.Op {
	case protocol.OpInventory:
		return protocol.Inventory{Revision: "rev-1", Hosts: []protocol.HostIdentity{{
			HostID:            os.Getenv("FAKEWORKER_HOST_ID"),
			InstallationID:    "install-1",
			FingerprintSHA256: "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
			Alias:             "fake",
			TrustState:        protocol.TrustLocal,
			MonitoringAccess:  protocol.AccessAllowed,
			Generation:        "g1",
		}}}, nil
	case protocol.OpHeartbeat:
		return protocol.Heartbeat{HostID: req.HostID, Generation: req.Generation, BootID: "boot-1", Sequence: 1, ObservedAt: now, ReceivedAt: now}, nil
	case protocol.OpSample:
		return protocol.Observation{
			HostID:     req.HostID,
			Generation: req.Generation,
			Sample: protocol.Sample{
				ID:         fmt.Sprintf("obs-%d", time.Now().UnixNano()),
				BootID:     "boot-1",
				Sequence:   1,
				ObservedAt: now,
				IntervalMS: 10000,
				Scope:      "host",
				CPU:        &protocol.CPUGroup{Group: protocol.Group{Status: protocol.CollectorOK, ObservedAt: &now}},
			},
		}, nil
	case protocol.OpCancel:
		return map[string]any{"acknowledged": true, "target_id": req.TargetID}, nil
	default:
		return nil, fmt.Errorf("unknown op")
	}
}

// The dashboard fixture exercises the production monitor without opening any
// real link or reusing enrolled devices. Only the fixture binary emits these values.
func dashboard(req protocol.WorkerRequest, now time.Time) (any, error) {
	const atlas = "host_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	const nova = "host_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	if req.Op == protocol.OpInventory {
		return protocol.Inventory{Revision: "dashboard-1", Hosts: []protocol.HostIdentity{
			{HostID: atlas, InstallationID: "preview-atlas", FingerprintSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", Alias: "Atlas · Pi", TrustState: protocol.TrustPaired, MonitoringAccess: protocol.AccessAllowed, Generation: "g1"},
			{HostID: nova, InstallationID: "preview-nova", FingerprintSHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Alias: "Nova", TrustState: protocol.TrustPaired, MonitoringAccess: protocol.AccessAllowed, Generation: "g1"},
		}}, nil
	}
	if req.Op == protocol.OpCancel {
		return map[string]any{"acknowledged": true, "target_id": req.TargetID}, nil
	}
	if req.HostID != atlas && req.HostID != nova {
		return nil, fmt.Errorf("unknown dashboard fixture host")
	}
	if dir := os.Getenv("FAKEWORKER_DASHBOARD_SWITCHES"); dir != "" {
		if _, err := os.Stat(filepath.Join(dir, req.HostID)); !os.IsNotExist(err) {
			return nil, fmt.Errorf("dashboard fixture host is unavailable")
		}
	}
	seq := uint64(now.UnixMilli())
	if req.Op == protocol.OpHeartbeat {
		return protocol.Heartbeat{HostID: req.HostID, Generation: req.Generation, BootID: "dashboard-boot", Sequence: seq, ObservedAt: now, ReceivedAt: now}, nil
	}
	if req.Op != protocol.OpSample {
		return nil, fmt.Errorf("unknown dashboard fixture op")
	}
	cpu, memory := float64(29), float64(46)
	if req.HostID == nova {
		cpu, memory = 62, 73
	}
	// Convert two independent fixture readings to the collector contract.
	group := protocol.Group{Status: protocol.CollectorOK, ObservedAt: &now}
	return protocol.Observation{HostID: req.HostID, Generation: req.Generation, Sample: protocol.Sample{
		ID: fmt.Sprintf("dashboard-%d", now.UnixNano()), BootID: "dashboard-boot", Sequence: seq,
		ObservedAt: now, IntervalMS: 10000, Scope: "host",
		CPU:    &protocol.CPUGroup{Group: group, UtilizationPercent: &cpu},
		Memory: &protocol.MemoryGroup{Group: group, UtilizationPercent: &memory},
	}}, nil
}
