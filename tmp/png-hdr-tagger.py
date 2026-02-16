#begin of png-hdr-tagger.py
#!/usr/bin/env python3
"""

What it does
------------
- Writes a PNG cICP chunk declaring colour primaries (cp), transfer characteristics (tc),
  matrix coefficients (mc) and full_range flag (frf).
- Defaults to BT.2020 + PQ + RGB matrix + full range (cp=9, tc=16, mc=0, frf=1).
- Optionally strips conflicting legacy colour chunks (sRGB/gAMA/cHRM/iCCP).

No external libraries required. Works with Python 3.10+ on Windows 11.
"""

import os
import struct
import zlib
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

PNG_SIG = b"\x89PNG\r\n\x1a\n"

# Common H.273 presets
PRESETS = {
    "BT.2100 PQ (BT.2020 primaries, full range)": dict(cp=9, tc=16, mc=0, full=True),
    "BT.2100 HLG (BT.2020 primaries, full range)": dict(cp=9, tc=18, mc=0, full=True),
    "sRGB (BT.709 primaries, full range)":         dict(cp=1, tc=13, mc=0, full=True),
}

CONFLICTING_CHUNKS = {b"sRGB", b"gAMA", b"cHRM", b"iCCP"}

def read_chunks(data: bytes):
    if not data.startswith(PNG_SIG):
        raise ValueError("Not a PNG file")
    pos = 8
    chunks = []
    L = len(data)
    while pos + 8 <= L:
        length = struct.unpack(">I", data[pos:pos+4])[0]; pos += 4
        ctype  = data[pos:pos+4]; pos += 4
        if pos + length + 4 > L:
            raise ValueError("Truncated PNG or invalid chunk length")
        cdata  = data[pos:pos+length]; pos += length
        crc    = struct.unpack(">I", data[pos:pos+4])[0]; pos += 4
        # Optional CRC check (warn only)
        if (zlib.crc32(ctype + cdata) & 0xFFFFFFFF) != crc:
            # silently accept but could log if needed
            pass
        chunks.append([ctype, cdata])
        if ctype == b"IEND":
            break
    return chunks

def write_chunks(chunks):
    out = bytearray(PNG_SIG)
    for ctype, cdata in chunks:
        out += struct.pack(">I", len(cdata))
        out += ctype
        out += cdata
        out += struct.pack(">I", zlib.crc32(ctype + cdata) & 0xFFFFFFFF)
    return bytes(out)

def add_cicp(chunks, cp, tc, mc, full, strip_conflicts=True):
    # Remove any existing cICP
    chunks = [c for c in chunks if c[0] != b"cICP"]

    # Optionally strip conflicting colour chunks
    if strip_conflicts:
        chunks = [c for c in chunks if c[0] not in CONFLICTING_CHUNKS]

    # Build cICP bytes
    if not (0 <= cp <= 255 and 0 <= tc <= 255 and 0 <= mc <= 255):
        raise ValueError("cICP values must be 0–255")
    frf = 1 if full else 0
    cicp_data = bytes([cp, tc, mc, frf])

    # Insert after IHDR
    out = []
    inserted = False
    for ctype, cdata in chunks:
        out.append([ctype, cdata])
        if not inserted and ctype == b"IHDR":
            out.append([b"cICP", cicp_data])
            inserted = True
    if not inserted:
        # If IHDR wasn't found (malformed), try to insert before IEND
        for i in range(len(out)-1, -1, -1):
            if out[i][0] == b"IEND":
                out.insert(i, [b"cICP", cicp_data])
                inserted = True
                break
        if not inserted:
            # Desperate fallback: append at end
            out.append([b"cICP", cicp_data])
    return out

def process_file(src: Path, dst: Path, cp: int, tc: int, mc: int, full: bool, strip_conflicts: bool):
    data = src.read_bytes()
    chunks = read_chunks(data)
    new_chunks = add_cicp(chunks, cp, tc, mc, full, strip_conflicts=strip_conflicts)
    dst.write_bytes(write_chunks(new_chunks))

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PNG HDR Tagger (cICP) v0.0.1")
        self.geometry("720x560")
        self.minsize(680, 520)

        self.files = []
        self.output_dir = None

        # --- Top: file controls
        frm_files = ttk.LabelFrame(self, text="Files")
        frm_files.pack(fill="x", padx=12, pady=(12, 8))

        btn_add = ttk.Button(frm_files, text="Add PNG files…", command=self.add_files)
        btn_add.pack(side="left", padx=8, pady=8)

        btn_clear = ttk.Button(frm_files, text="Clear list", command=self.clear_files)
        btn_clear.pack(side="left", padx=(0,8), pady=8)

        btn_choose_out = ttk.Button(frm_files, text="Choose output folder…", command=self.choose_output)
        btn_choose_out.pack(side="right", padx=8, pady=8)

        self.lbl_out = ttk.Label(frm_files, text="Output: (not set — will write next to originals)")
        self.lbl_out.pack(side="right", padx=8, pady=8)

        # Listbox for files
        frm_list = ttk.Frame(self)
        frm_list.pack(fill="both", expand=True, padx=12, pady=(0,8))
        self.lb = tk.Listbox(frm_list, selectmode="extended")
        self.lb.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(frm_list, orient="vertical", command=self.lb.yview)
        sb.pack(side="right", fill="y")
        self.lb.config(yscrollcommand=sb.set)

        # --- Middle: options
        frm_opts = ttk.LabelFrame(self, text="HDR Tag Options (cICP)")
        frm_opts.pack(fill="x", padx=12, pady=(0,8))

        # Preset vs Custom
        self.mode = tk.StringVar(value="preset")
        rb1 = ttk.Radiobutton(frm_opts, text="Preset", variable=self.mode, value="preset", command=self._toggle_mode)
        rb2 = ttk.Radiobutton(frm_opts, text="Custom", variable=self.mode, value="custom", command=self._toggle_mode)
        rb1.grid(row=0, column=0, padx=8, pady=8, sticky="w")
        rb2.grid(row=0, column=1, padx=8, pady=8, sticky="w")

        self.preset = tk.StringVar(value=list(PRESETS.keys())[0])
        self.cmb_preset = ttk.Combobox(frm_opts, textvariable=self.preset, values=list(PRESETS.keys()), state="readonly", width=44)
        self.cmb_preset.grid(row=0, column=2, padx=8, pady=8, sticky="w", columnspan=2)

        # Custom fields
        ttk.Label(frm_opts, text="cp (primaries):").grid(row=1, column=0, padx=8, pady=4, sticky="e")
        ttk.Label(frm_opts, text="tc (transfer):").grid(row=1, column=1, padx=8, pady=4, sticky="e")
        ttk.Label(frm_opts, text="mc (matrix):").grid(row=1, column=2, padx=8, pady=4, sticky="e")
        ttk.Label(frm_opts, text="full range:").grid(row=1, column=3, padx=8, pady=4, sticky="e")

        self.sp_cp = tk.Spinbox(frm_opts, from_=0, to=255, width=5, state="disabled")
        self.sp_tc = tk.Spinbox(frm_opts, from_=0, to=255, width=5, state="disabled")
        self.sp_mc = tk.Spinbox(frm_opts, from_=0, to=255, width=5, state="disabled")
        self.var_full = tk.BooleanVar(value=True)
        self.chk_full = ttk.Checkbutton(frm_opts, variable=self.var_full, state="disabled")

        self.sp_cp.grid(row=2, column=0, padx=8, pady=4, sticky="w")
        self.sp_tc.grid(row=2, column=1, padx=8, pady=4, sticky="w")
        self.sp_mc.grid(row=2, column=2, padx=8, pady=4, sticky="w")
        self.chk_full.grid(row=2, column=3, padx=8, pady=4, sticky="w")

        # Other options
        self.var_strip = tk.BooleanVar(value=True)
        self.chk_strip = ttk.Checkbutton(frm_opts, text="Strip conflicting chunks (sRGB/gAMA/cHRM/iCCP)", variable=self.var_strip)
        self.chk_strip.grid(row=3, column=0, columnspan=3, padx=8, pady=(8,4), sticky="w")

        self.var_overwrite = tk.BooleanVar(value=False)
        self.chk_overwrite = ttk.Checkbutton(frm_opts, text="Overwrite originals (make .bak backups)", variable=self.var_overwrite, command=self._toggle_overwrite)
        self.chk_overwrite.grid(row=3, column=3, padx=8, pady=(8,4), sticky="w")

        # --- Bottom: run + progress + log
        frm_bottom = ttk.Frame(self)
        frm_bottom.pack(fill="x", padx=12, pady=(0,8))

        self.btn_run = ttk.Button(frm_bottom, text="Tag files", command=self.run)
        self.btn_run.pack(side="left", padx=8, pady=8)

        self.pb = ttk.Progressbar(frm_bottom, mode="determinate")
        self.pb.pack(side="left", fill="x", expand=True, padx=8, pady=8)

        self.btn_about = ttk.Button(frm_bottom, text="About", command=self.show_about)
        self.btn_about.pack(side="right", padx=8, pady=8)

        frm_log = ttk.LabelFrame(self, text="Log")
        frm_log.pack(fill="both", expand=False, padx=12, pady=(0,12))
        self.txt = tk.Text(frm_log, height=8, wrap="word", state="disabled")
        self.txt.pack(fill="both", expand=True, padx=8, pady=8)

        self._toggle_mode()

    # --- UI helpers
    def log(self, msg: str):
        self.txt.configure(state="normal")
        self.txt.insert("end", msg + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")
        self.update_idletasks()

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Select PNG files",
            filetypes=[("PNG images", "*.png"), ("All files", "*.*")],
        )
        for p in paths:
            if p not in self.files:
                self.files.append(p)
                self.lb.insert("end", p)

    def clear_files(self):
        self.files.clear()
        self.lb.delete(0, "end")

    def choose_output(self):
        d = filedialog.askdirectory(title="Choose output folder")
        if d:
            self.output_dir = Path(d)
            self.lbl_out.config(text=f"Output: {self.output_dir}")
            # If output folder is set, disable overwrite
            self.var_overwrite.set(False)
            self.chk_overwrite.state(["!selected"])

    def _toggle_mode(self):
        is_custom = (self.mode.get() == "custom")
        state = "normal" if is_custom else "disabled"
        for w in (self.sp_cp, self.sp_tc, self.sp_mc, self.chk_full):
            w.configure(state=state)
        self.cmb_preset.configure(state="disabled" if is_custom else "readonly")
        if not is_custom:
            # Set spinboxes to preset values for visibility (read-only)
            p = PRESETS[self.preset.get()]
            self.sp_cp.delete(0, "end"); self.sp_cp.insert(0, p["cp"])
            self.sp_tc.delete(0, "end"); self.sp_tc.insert(0, p["tc"])
            self.sp_mc.delete(0, "end"); self.sp_mc.insert(0, p["mc"])
            self.var_full.set(p["full"])

    def _toggle_overwrite(self):
        if self.var_overwrite.get():
            self.output_dir = None
            self.lbl_out.config(text="Output: (overwrite originals with .bak backups)")

    def current_params(self):
        if self.mode.get() == "preset":
            return PRESETS[self.preset.get()]
        else:
            try:
                cp = int(self.sp_cp.get())
                tc = int(self.sp_tc.get())
                mc = int(self.sp_mc.get())
                full = bool(self.var_full.get())
            except ValueError:
                raise ValueError("cp/tc/mc must be integers 0–255")
            if not (0 <= cp <= 255 and 0 <= tc <= 255 and 0 <= mc <= 255):
                raise ValueError("cp/tc/mc must be in 0–255")
            return dict(cp=cp, tc=tc, mc=mc, full=full)

    def run(self):
        if not self.files:
            messagebox.showwarning("No files", "Please add one or more PNG files.")
            return
        try:
            params = self.current_params()
        except Exception as e:
            messagebox.showerror("Invalid parameters", str(e))
            return

        strip_conflicts = bool(self.var_strip.get())
        overwrite = bool(self.var_overwrite.get())

        total = len(self.files)
        self.pb.configure(maximum=total, value=0)
        self.log(f"Starting… cICP(cp={params['cp']}, tc={params['tc']}, mc={params['mc']}, full={int(params['full'])}); strip_conflicts={strip_conflicts}; overwrite={overwrite}")
        failures = 0

        for idx, f in enumerate(self.files, start=1):
            try:
                src = Path(f)
                if overwrite:
                    # Make backup then overwrite
                    backup = src.with_suffix(src.suffix + ".bak")
                    if not backup.exists():
                        backup.write_bytes(src.read_bytes())
                    dst = src
                else:
                    if self.output_dir:
                        dst = self.output_dir / src.name
                    else:
                        dst = src.with_name(src.stem + "_cicp" + src.suffix)

                process_file(src, dst, params["cp"], params["tc"], params["mc"], params["full"], strip_conflicts)
                self.log(f"✓ {src.name} → {dst.name}")
            except Exception as e:
                failures += 1
                self.log(f"✗ {f}: {e}")
            finally:
                self.pb.configure(value=idx)
                self.update_idletasks()

        if failures == 0:
            self.log("Done. All files processed successfully.")
            messagebox.showinfo("Done", "All files processed successfully.")
        else:
            self.log(f"Finished with {failures} error(s).")
            messagebox.showwarning("Finished", f"Finished with {failures} error(s). See log for details.")

    def show_about(self):
        messagebox.showinfo(
            "About",
            "PNG HDR Tagger (cICP)\n\n"
            "Adds or replaces PNG cICP HDR signalling.\n"
            "Defaults: BT.2020 + PQ + RGB matrix + full range (9,16,0,1).\n\n"
            "Tip: Only tag files that are already encoded for PQ/HLG.\n"
            "Author: ChatGPT"
        )

def main():
    app = App()
    app.mainloop()

if __name__ == "__main__":
    main()
# end of png-hdr-tagger.py
