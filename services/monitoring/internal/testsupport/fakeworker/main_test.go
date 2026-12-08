package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/odessy/odessy/services/monitoring/internal/protocol"
)

func TestDashboardDisconnectIsTargetScoped(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FAKEWORKER_DASHBOARD_SWITCHES", dir)
	now := time.Now()
	data, err := dashboard(protocol.WorkerRequest{Op: protocol.OpInventory}, now)
	if err != nil {
		t.Fatal(err)
	}
	hosts := data.(protocol.Inventory).Hosts
	target := filepath.Join(dir, hosts[0].HostID)
	if err := os.WriteFile(target, nil, 0600); err != nil {
		t.Fatal(err)
	}
	for _, op := range []string{protocol.OpHeartbeat, protocol.OpSample} {
		if _, err := dashboard(protocol.WorkerRequest{Op: op, HostID: hosts[0].HostID}, now); err == nil {
			t.Fatalf("disconnected host answered %s", op)
		}
		if _, err := dashboard(protocol.WorkerRequest{Op: op, HostID: hosts[1].HostID}, now); err != nil {
			t.Fatalf("untouched host stopped answering %s: %v", op, err)
		}
	}
	if err := os.Remove(target); err != nil {
		t.Fatal(err)
	}
	if _, err := dashboard(protocol.WorkerRequest{Op: protocol.OpSample, HostID: hosts[0].HostID}, now); err != nil {
		t.Fatalf("reconnected host did not sample: %v", err)
	}
}
