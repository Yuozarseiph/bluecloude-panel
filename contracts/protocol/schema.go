// Package protocol implements only the JSON Schema subset used by the v1 contracts.
package protocol

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

type Schema map[string]any

type Contracts struct{ Request, Response Schema }

// Decode rejects duplicate object keys (which otherwise have ambiguous meaning),
// trailing values, and excessively nested data. Numbers retain their lexical form.
func Decode(raw []byte) (any, error) {
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	var parse func(int) (any, error)
	parse = func(depth int) (any, error) {
		if depth > 16 {
			return nil, errors.New("maximum nesting exceeded")
		}
		t, err := d.Token()
		if err != nil {
			return nil, err
		}
		switch t {
		case json.Delim('{'):
			m := map[string]any{}
			for d.More() {
				k, e := d.Token()
				if e != nil {
					return nil, e
				}
				key, ok := k.(string)
				if !ok {
					return nil, errors.New("invalid key")
				}
				if _, exists := m[key]; exists {
					return nil, errors.New("duplicate key")
				}
				v, e := parse(depth + 1)
				if e != nil {
					return nil, e
				}
				m[key] = v
			}
			_, err = d.Token()
			return m, err
		case json.Delim('['):
			a := []any{}
			for d.More() {
				v, e := parse(depth + 1)
				if e != nil {
					return nil, e
				}
				a = append(a, v)
			}
			_, err = d.Token()
			return a, err
		default:
			return t, nil
		}
	}
	v, err := parse(0)
	if err != nil {
		return nil, err
	}
	if _, err = d.Token(); err != io.EOF {
		return nil, errors.New("trailing JSON")
	}
	return v, nil
}

func Load(dir string) (Contracts, error) {
	read := func(name string) (Schema, error) {
		raw, e := os.ReadFile(filepath.Join(dir, name+".schema.json"))
		if e != nil {
			return nil, e
		}
		v, e := Decode(raw)
		if e != nil {
			return nil, e
		}
		m, ok := v.(map[string]any)
		if !ok {
			return nil, errors.New("schema is not an object")
		}
		s := Schema(m)
		return s, s.check()
	}
	req, e := read("request")
	if e != nil {
		return Contracts{}, e
	}
	res, e := read("response")
	return Contracts{req, res}, e
}

// Fail closed if new schema vocabulary is introduced without implementing it here.
func (s Schema) check() error {
	for k := range s {
		switch k {
		case "$schema", "type", "const", "pattern", "required", "properties", "additionalProperties":
		default:
			return fmt.Errorf("unsupported schema keyword %s", k)
		}
	}
	t, ok := s["type"].(string)
	if !ok {
		return errors.New("missing schema type")
	}
	switch t {
	case "object":
		if s["additionalProperties"] != false {
			return errors.New("object must reject additional properties")
		}
		p, ok := s["properties"].(map[string]any)
		if !ok {
			return errors.New("invalid properties")
		}
		r, ok := s["required"].([]any)
		if !ok {
			return errors.New("invalid required")
		}
		for _, k := range r {
			key, ok := k.(string)
			if !ok || p[key] == nil {
				return errors.New("invalid required field")
			}
		}
		for _, v := range p {
			m, ok := v.(map[string]any)
			if !ok {
				return errors.New("invalid property schema")
			}
			if e := Schema(m).check(); e != nil {
				return e
			}
		}
	case "string":
		if p, exists := s["pattern"]; exists {
			pat, ok := p.(string)
			if !ok {
				return errors.New("invalid pattern")
			}
			if _, e := regexp.Compile(pat); e != nil {
				return e
			}
		}
	case "integer":
	default:
		return errors.New("unsupported schema type")
	}
	return nil
}

func (s Schema) Validate(v any) error {
	switch s["type"] {
	case "object":
		m, ok := v.(map[string]any)
		if !ok {
			return errors.New("expected object")
		}
		p := s["properties"].(map[string]any)
		for _, r := range s["required"].([]any) {
			if _, ok := m[r.(string)]; !ok {
				return errors.New("required field absent")
			}
		}
		for k, x := range m {
			ps, ok := p[k].(map[string]any)
			if !ok {
				return errors.New("unknown field")
			}
			if e := Schema(ps).Validate(x); e != nil {
				return e
			}
		}
	case "string":
		str, ok := v.(string)
		if !ok {
			return errors.New("expected string")
		}
		if p, ok := s["pattern"].(string); ok && !regexp.MustCompile(p).MatchString(str) {
			return errors.New("pattern mismatch")
		}
	case "integer":
		n, ok := v.(json.Number)
		if !ok || strings.ContainsAny(n.String(), ".eE") {
			return errors.New("expected integer")
		}
	default:
		return errors.New("unsupported type")
	}
	if c, ok := s["const"]; ok {
		switch c.(type) {
		case string, json.Number:
			if c != v {
				return errors.New("constant mismatch")
			}
		default:
			return errors.New("unsupported constant")
		}
	}
	return nil
}
