# Windows Tk runtime

`tk86t.dll` is a 64-bit build of Tk 8.6.12. It uses Tcl 8.6 stubs and loads with the Tcl bundled by 64-bit Python 3.10. The included patch gives SimSun priority as the Windows fallback for serif fonts. Times New Roman still supplies its own glyphs, including printable ASCII.

- Upstream revision [Tk core-8-6-12](https://github.com/tcltk/tk/tree/core-8-6-12)
- License [Tk-license.terms](Tk-license.terms)
- Source change [tk-font-fallback.patch](tk-font-fallback.patch)

To rebuild with MinGW-w64, build threaded 64-bit [Tcl 8.6.12](https://github.com/tcltk/tcl/tree/core-8-6-12) in its `win` directory using `./configure --enable-64bit` and `make`. Apply the included patch to Tk, run `./configure --enable-64bit --with-tcl=/path/to/tcl/win` and `make` in Tk's `win` directory, then copy `tk86.dll` to `src/runtime/tk86t.dll`.
