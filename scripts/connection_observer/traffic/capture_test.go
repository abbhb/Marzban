package marzbantraffic

import (
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	xnet "github.com/xtls/xray-core/common/net"
)

func testCapture(t *testing.T, maxBytes int64) (*capture, string) {
	t.Helper()
	dir := t.TempDir()
	now := time.Now()
	spec := control{
		ID: strings.Repeat("a", 32), Identity: "7.alice", Node: "fixture",
		Start: now, End: now.Add(time.Minute), MaxBytes: maxBytes,
	}
	writer := openCapture(dir, spec)
	if writer == nil {
		t.Fatal("capture was not opened")
	}
	t.Cleanup(func() { writer.finish("test") })
	return writer, filepath.Join(dir, spec.ID+".jsonl")
}

func readEvents(t *testing.T, path string) []event {
	t.Helper()
	value, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var events []event
	for _, line := range strings.Split(strings.TrimSuffix(string(value), "\n"), "\n") {
		var row event
		if err := json.Unmarshal([]byte(line), &row); err != nil {
			t.Fatal(err)
		}
		events = append(events, row)
	}
	return events
}

func TestSizeLimitPreservesRowsAndStaysClosedOnRestart(t *testing.T) {
	writer, path := testCapture(t, 4096)
	writer.write(event{Event: "request", Target: "tcp:fixture.test:443"})
	writer.write(event{Event: "request", Target: strings.Repeat("x", 4000)})
	writer.write(event{Event: "request", Target: "tcp:after-limit.test:443"})
	events := readEvents(t, path)
	if len(events) != 3 || events[1].Target != "tcp:fixture.test:443" ||
		events[2].Event != "capture_finished" || events[2].Outcome != "size_limit" {
		t.Fatalf("unexpected events: %+v", events)
	}
	reopened := openCapture(filepath.Dir(path), writer.control)
	if reopened == nil || reopened.file != nil {
		t.Fatal("terminal capture was reopened")
	}
	if after := readEvents(t, path); len(after) != len(events) {
		t.Fatal("terminal file changed after restarting")
	}
}

func TestUDPMultipleDestinationsAndReplyEvidence(t *testing.T) {
	writer, path := testCapture(t, 1<<20)
	flow := &UDPFlow{trace: &request{
		capture: writer, event: event{RequestID: "udp-request", Network: "udp", Target: "udp:one.test:443"},
	}}
	first, _ := xnet.ParseDestination("udp:one.test:443")
	second, _ := xnet.ParseDestination("udp:two.test:443")
	one := &net.UDPAddr{IP: net.ParseIP("192.0.2.1"), Port: 443}
	two := &net.UDPAddr{IP: net.ParseIP("2001:db8::2"), Port: 443}
	flow.Wrote(first, one, 35, nil)
	flow.Wrote(first, one, 34, nil)
	flow.Wrote(second, two, 51, nil)
	flow.Reply(two, 18, "received")
	flow.Send(second, nil, 0, "failed", "dns")
	events := readEvents(t, path)
	if len(events) != 5 || events[1].Target != first.String() || events[2].Target != second.String() ||
		events[2].RemoteFamily != "IPv6" || events[3].Event != "udp_reply" ||
		events[3].Remote != two.String() || *events[3].DatagramBytes != 18 ||
		events[4].Error != "dns" {
		t.Fatalf("unexpected events: %+v", events)
	}
}
