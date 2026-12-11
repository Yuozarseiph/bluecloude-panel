package auth

import (
	"bytes"
	"encoding/base64"
	"strings"
	"testing"
)

func TestNormalizeLogin(t *testing.T) {
	for _, s := range []string{"ab", "-admin", "admin ", " admin", "a/b", "a\x00b", "管理员", strings.Repeat("a", 65)} {
		if _, err := NormalizeLogin(s); err == nil {
			t.Errorf("accepted invalid login %q", s)
		}
	}
	for in, want := range map[string]string{"AdMin": "admin", "User.Name_1-2": "user.name_1-2", strings.Repeat("a", 64): strings.Repeat("a", 64)} {
		got, err := NormalizeLogin(in)
		if err != nil || got != want {
			t.Errorf("normalize %q: %q, %v", in, got, err)
		}
	}
}
func TestNewPasswordPolicy(t *testing.T) {
	for _, p := range [][]byte{nil, []byte("short"), bytes.Repeat([]byte("a"), 257), []byte("123456789012345"), []byte("Administrator123"), []byte("some-long-login-name"), []byte("               "), []byte("valid-looking\x00password"), []byte("valid-looking\npassword"), {0xff}} {
		if ValidateNewPassword("some-long-login-name", p) == nil {
			t.Error("accepted invalid password fixture")
		}
	}
	for _, p := range [][]byte{[]byte("some long independent passphrase"), bytes.Repeat([]byte("a"), 256), []byte(strings.Repeat("س", 15)), []byte("  a long passphrase  ")} {
		if err := ValidateNewPassword("admin", p); err != nil {
			t.Fatal(err)
		}
	}
}
func TestPHCStrictProfile(t *testing.T) {
	enc := base64.RawStdEncoding
	good := phcPrefix + enc.EncodeToString(make([]byte, SaltBytes)) + "$" + enc.EncodeToString(make([]byte, DigestBytes))
	if _, _, err := parseHash(good); err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{"", strings.Repeat("x", 4096), strings.Replace(good, "65536", "9999999999", 1), strings.Replace(good, "t=3", "t=0", 1), strings.Replace(good, "p=2", "p=99", 1), strings.Replace(good, "v=19", "v=16", 1), strings.Replace(good, "argon2id", "argon2i", 1), good + "=", good + "$", good[:len(good)-1], good[:len(good)-1] + "B", good[:len(good)-1] + "\n"} {
		if _, _, err := parseHash(bad); err == nil {
			t.Error("accepted malformed PHC fixture")
		}
	}
}
