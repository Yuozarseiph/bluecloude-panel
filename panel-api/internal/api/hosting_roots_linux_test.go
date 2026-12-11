package api

import "testing"

func TestPlanHostingRoots(t *testing.T) {
	domains := []string{"example.test", "shop.example.test", "second.test"}
	plan, err := planHostingRoots(42, domains, "example.test", map[string]string{"shop.example.test": "apps/shop"})
	if err != nil {
		t.Fatal(err)
	}
	if plan.Home != "/home/bcacct-42" || plan.LinuxName != "bcacct-42" ||
		plan.Roots["example.test"] != "public_html" || plan.Roots["shop.example.test"] != "apps/shop" ||
		plan.Roots["second.test"] != "second.test" {
		t.Fatalf("unexpected plan: %+v", plan)
	}

	for _, tc := range []struct {
		name    string
		primary string
		custom  map[string]string
	}{
		{"absent primary", "unknown.test", nil},
		{"other account domain", "example.test", map[string]string{"unknown.test": "web"}},
		{"duplicate root", "example.test", map[string]string{"second.test": "public_html"}},
		{"nested root", "example.test", map[string]string{"second.test": "public_html/shop"}},
		{"traversal", "example.test", map[string]string{"second.test": "public_html/../secret"}},
		{"absolute", "example.test", map[string]string{"second.test": "/var/www"}},
		{"hidden component", "example.test", map[string]string{"second.test": "web/.ssh"}},
		{"empty component", "example.test", map[string]string{"second.test": "web//app"}},
		{"backslash", "example.test", map[string]string{"second.test": "web\\app"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := planHostingRoots(42, domains, tc.primary, tc.custom); err == nil {
				t.Fatal("invalid layout accepted")
			}
		})
	}
}
