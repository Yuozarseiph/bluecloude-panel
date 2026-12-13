package main

import (
	"errors"
	"fmt"
	"os"
	"regexp"
	"strings"
	"syscall"
)

const profilePath = "/etc/hosting-panel/deployment-profile"

var reviewedCommitPattern = regexp.MustCompile(`^[0-9a-f]{40}$`)

func deploymentProfileAt(path string) (string, error) {
	info, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return "legacy", nil
	}
	if err != nil {
		return "", err
	}
	st, ok := info.Sys().(*syscall.Stat_t)
	if !ok || !info.Mode().IsRegular() || info.Mode().Perm() != 0644 || info.Mode()&(os.ModeSetuid|os.ModeSetgid|os.ModeSticky) != 0 || st.Uid != 0 || st.Gid != 0 || st.Nlink != 1 || info.Size() > 32 {
		return "", errors.New("unsafe deployment profile")
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	switch string(b) {
	case "server\n":
		return "server", nil
	case "development\n":
		return "development", nil
	default:
		return "", errors.New("invalid deployment profile")
	}
}
func deploymentProfile() (string, error) { return deploymentProfileAt(profilePath) }
func developmentAllowed(profile string) error {
	if profile != "development" {
		return errors.New("QA is disabled outside an explicitly marked development installation; do not run standalone QA scripts on servers")
	}
	return nil
}
func requireDevelopment() error {
	profile, err := deploymentProfile()
	if err != nil {
		return err
	}
	return developmentAllowed(profile)
}
func reviewedRevision(head, requested string) error {
	if !reviewedCommitPattern.MatchString(requested) || requested != head {
		return errors.New("server update requires the full reviewed commit matching clean HEAD; fetch and fast-forward explicitly first")
	}
	return nil
}
func showProfile() error {
	p, err := deploymentProfile()
	if err != nil {
		return err
	}
	fmt.Println(p)
	if p == "legacy" {
		fmt.Println("Unclassified historical installation. Complete the explicit development update before QA; no automatic server conversion.")
	}
	return nil
}
func menuForProfile(menu, profile string) string {
	if profile == "development" {
		return menu
	}
	if profile == "server" {
		menu = strings.ReplaceAll(menu, "4) Update from main", "4) Update reviewed local revision")
	}
	var lines []string
	for _, line := range strings.Split(menu, "\n") {
		hidden := false
		for _, prefix := range []string{"5) ", "6) ", "7) ", "8) ", "17) ", "23) ", "25) "} {
			if strings.HasPrefix(line, prefix) {
				hidden = true
				break
			}
		}
		if !hidden {
			lines = append(lines, line)
		}
	}
	return strings.Join(lines, "\n")
}
