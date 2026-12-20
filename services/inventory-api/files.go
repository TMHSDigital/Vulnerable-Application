package main

import (
	"io"
	"io/fs"
	"mime"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strings"
)

const imagesDir = "images"

func contentType(name string) string {
	if t := mime.TypeByExtension(path.Ext(name)); t != "" {
		return t
	}
	return "application/octet-stream"
}

func serveOpened(w http.ResponseWriter, r *http.Request, f fs.File, name string) {
	info, err := f.Stat()
	if err != nil || info.IsDir() {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	w.Header().Set("Content-Type", contentType(name))
	w.Header().Set("Cache-Control", "public, max-age=3600")
	if rs, ok := f.(io.ReadSeeker); ok {
		http.ServeContent(w, r, "", info.ModTime(), rs)
		return
	}
	io.Copy(w, f)
}

// image serves product and category pictures from the images folder of the data volume.
func (s *server) image(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	if name == "" || strings.HasPrefix(name, ".") || strings.HasPrefix(name, "/") {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	f, err := s.data.Open(path.Clean(imagesDir + "/" + name))
	if err != nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	defer f.Close()
	serveOpened(w, r, f, name)
}

// datasheet serves the plain-text product sheets.
func (s *server) datasheet(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	full := filepath.Join(s.sheetsDir, name)
	rel, err := filepath.Rel(s.sheetsDir, full)
	if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	f, err := os.Open(full)
	if err != nil {
		writeError(w, http.StatusNotFound, "not found")
		return
	}
	defer f.Close()
	serveOpened(w, r, f, name)
}
