package marzbantraffic

import (
	"bytes"
	"encoding/json"
	"log"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

const (
	timestampFormat = "2006-01-02T15:04:05.000000000Z"
	finishReserve   = 2048
	maxRecordSize   = 1 << 16
)

var (
	identityPattern = regexp.MustCompile(`^([1-9][0-9]{0,18})\.[A-Za-z0-9_.@-]{1,34}$`)
	capturePattern  = regexp.MustCompile(`^[0-9a-f]{32}$`)
	active          atomic.Pointer[map[string]*capture]
)

type control struct {
	ID        string    `json:"capture_id"`
	Identity  string    `json:"identity"`
	Node      string    `json:"node"`
	Start     time.Time `json:"starts_at"`
	End       time.Time `json:"expires_at"`
	StoppedAt time.Time `json:"stopped_at"`
	MaxBytes  int64     `json:"max_bytes"`
}

type capture struct {
	control
	mu   sync.Mutex
	file *os.File
	size int64
	done atomic.Bool
}

func init() {
	if len(os.Args) < 2 || os.Args[1] != "run" {
		return
	}
	for _, arg := range os.Args[2:] {
		flag := strings.TrimLeft(arg, "-")
		if flag == "test" || strings.HasPrefix(flag, "test=") {
			return
		}
	}
	dir := os.Getenv("MARZBAN_TRAFFIC_DIAGNOSTICS_DIR")
	if dir == "" {
		dir = defaultDirectory
	}
	if filepath.IsAbs(dir) {
		go watch(dir)
	}
}

func privatePath(path string, mode os.FileMode) bool {
	info, err := os.Lstat(path)
	return err == nil && info.Mode().Type() == mode && info.Mode().Perm()&0077 == 0
}

func watch(dir string) {
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	var lock *os.File
	current := map[string]*capture{}
	for {
		if lock == nil {
			lock = lockDirectory(dir)
			if lock != nil {
				defer lock.Close()
			}
		}
		if lock != nil {
			current = refresh(dir, current, time.Now())
		}
		<-ticker.C
	}
}

func lockDirectory(dir string) *os.File {
	if !privatePath(dir, os.ModeDir) {
		return nil
	}
	path := filepath.Join(dir, ".core.lock")
	if _, err := os.Lstat(path); !os.IsNotExist(err) && !privatePath(path, 0) {
		return nil
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return nil
	}
	if syscall.Flock(int(file.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil {
		file.Close()
		return nil
	}
	return file
}

func refresh(dir string, previous map[string]*capture, now time.Time) map[string]*capture {
	entries, _ := os.ReadDir(dir)
	next := make(map[string]*capture)
	for _, entry := range entries {
		userDir := filepath.Join(dir, entry.Name())
		path := filepath.Join(userDir, "capture.json")
		if !entry.IsDir() || !privatePath(userDir, os.ModeDir) || !privatePath(path, 0) {
			continue
		}
		data, err := os.ReadFile(path)
		var spec control
		if err != nil || len(data) > 4096 || json.Unmarshal(data, &spec) != nil || !spec.valid(entry.Name()) {
			continue
		}
		old := previous[spec.Identity]
		if !spec.StoppedAt.IsZero() || !now.Before(spec.End) {
			if old != nil && old.ID == spec.ID {
				reason := "expired"
				if !spec.StoppedAt.IsZero() {
					reason = "stopped"
				}
				old.finish(reason)
			}
			continue
		}
		if now.Before(spec.Start) {
			continue
		}
		if old != nil && old.ID == spec.ID {
			next[spec.Identity] = old
		} else if writer := openCapture(userDir, spec); writer != nil {
			next[spec.Identity] = writer
		}
	}
	active.Store(&next)
	for identity, old := range previous {
		if next[identity] != old {
			old.finish("control_removed")
		}
	}
	return next
}

func (c control) valid(userDir string) bool {
	id := identityPattern.FindStringSubmatch(c.Identity)
	return len(id) == 2 && id[1] == userDir && capturePattern.MatchString(c.ID) &&
		len(c.Node) > 0 && len(c.Node) <= 100 && !c.Start.IsZero() &&
		c.End.After(c.Start) && c.End.Sub(c.Start) <= time.Hour &&
		c.MaxBytes >= 1<<20 && c.MaxBytes <= 512<<20
}

func openCapture(dir string, spec control) *capture {
	path := filepath.Join(dir, spec.ID+".jsonl")
	if _, err := os.Lstat(path); !os.IsNotExist(err) && !privatePath(path, 0) {
		return nil
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR|os.O_APPEND, 0600)
	if err != nil {
		return nil
	}
	info, err := file.Stat()
	if err != nil {
		file.Close()
		return nil
	}
	c := &capture{control: spec, file: file, size: info.Size()}
	start := "capture_started"
	if c.size > 0 {
		// Recover a partially written line without replaying or overwriting
		// complete records. Terminal captures stay closed after a restart.
		tail := make([]byte, min(c.size, 2*maxRecordSize))
		if _, err := file.ReadAt(tail, c.size-int64(len(tail))); err != nil {
			file.Close()
			return nil
		}
		lastNewline := bytes.LastIndexByte(tail, '\n')
		if lastNewline != len(tail)-1 {
			if lastNewline < 0 && c.size > int64(len(tail)) {
				file.Close()
				return nil
			}
			c.size -= int64(len(tail) - lastNewline - 1)
			if file.Truncate(c.size) != nil {
				file.Close()
				return nil
			}
		}
		if lastNewline >= 0 {
			last := tail[bytes.LastIndexByte(tail[:lastNewline], '\n')+1 : lastNewline]
			var record event
			if json.Unmarshal(last, &record) == nil && record.Event == "capture_finished" {
				file.Close()
				c.file = nil
				c.done.Store(true)
				return c
			}
		}
		start = "capture_resumed"
	}
	c.write(event{Event: start})
	return c
}

func (c *capture) encode(e event, now time.Time) []byte {
	e.Version, e.CaptureID = 1, c.ID
	e.Identity, e.Node = c.Identity, c.Node
	e.Timestamp = now.UTC().Format(timestampFormat)
	data, _ := json.Marshal(e)
	return append(data, '\n')
}

func (c *capture) append(data []byte) error {
	n, err := c.file.Write(data)
	if err != nil {
		if n > 0 {
			_ = c.file.Truncate(c.size)
		}
		return err
	}
	c.size += int64(n)
	return nil
}

func (c *capture) write(e event) {
	c.mu.Lock()
	defer c.mu.Unlock()
	now := time.Now()
	if c.file == nil || !now.Before(c.End) {
		return
	}
	data := c.encode(e, now)
	if len(data) > maxRecordSize {
		c.closeFile("record_too_large")
		return
	}
	if c.size+int64(len(data)) > c.MaxBytes-finishReserve {
		c.closeFile("size_limit")
		return
	}
	if c.append(data) != nil {
		c.closeFile("write_error")
	}
}

func (c *capture) finish(reason string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.file != nil {
		c.closeFile(reason)
	}
}

func (c *capture) closeFile(reason string) {
	c.done.Store(true)
	err := c.append(c.encode(event{Event: "capture_finished", Outcome: reason}, time.Now()))
	syncErr := c.file.Sync()
	closeErr := c.file.Close()
	c.file = nil
	if reason == "write_error" || err != nil || syncErr != nil || closeErr != nil {
		log.Printf("Marzban traffic diagnostics could not write capture %s", c.ID)
	}
}
