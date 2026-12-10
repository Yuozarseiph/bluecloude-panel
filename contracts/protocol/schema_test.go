package protocol

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestSharedFixtures(t *testing.T) {
	dir := filepath.Join("..", "agent", "v1")
	c, e := Load(dir)
	if e != nil {
		t.Fatal(e)
	}
	raw, e := os.ReadFile(filepath.Join(dir, "fixtures.json"))
	if e != nil {
		t.Fatal(e)
	}
	var f map[string][]struct {
		Valid bool            `json:"valid"`
		Value json.RawMessage `json:"value"`
	}
	if e = json.Unmarshal(raw, &f); e != nil {
		t.Fatal(e)
	}
	for name, cases := range f {
		schema := c.Request
		if name == "response" {
			schema = c.Response
		}
		for i, tc := range cases {
			v, e := Decode(tc.Value)
			if e == nil {
				e = schema.Validate(v)
			}
			if (e == nil) != tc.Valid {
				t.Errorf("%s[%d]: %v", name, i, e)
			}
		}
	}
}
func TestInvalidJSON(t *testing.T) {
	for _, raw := range []string{`{"a":1,"a":2}`, `{} {}`, `{"a": [}`, `{"a":{"b":1,"b":2}}`} {
		if _, e := Decode([]byte(raw)); e == nil {
			t.Errorf("accepted %s", raw)
		}
	}
}
