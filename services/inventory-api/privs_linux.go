package main

import (
	"os"
	"syscall"
)

// dropPrivileges switches a process started as root to the service account.
func dropPrivileges(uid int) error {
	if os.Getuid() != 0 || uid == 0 {
		return nil
	}
	if err := syscall.Setgroups(nil); err != nil {
		return err
	}
	if err := syscall.Setgid(uid); err != nil {
		return err
	}
	return syscall.Setuid(uid)
}
