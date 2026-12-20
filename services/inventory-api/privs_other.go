//go:build !linux

package main

func dropPrivileges(int) error { return nil }
