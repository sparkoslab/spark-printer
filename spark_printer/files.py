"""The picture of the plate, taken out of the print file on the printer (FTPS, port 990). Only reads."""
import ftplib
import re
import ssl
import tempfile
import zipfile

from .bambu import tls

MAX_FILE, MAX_PICTURE = 400_000_000, 8_000_000


class Reused(ssl.SSLSocket):
    def unwrap(self):                                  # the printer never says a proper goodbye on the data line
        pass


class Ftps(ftplib.FTP_TLS):
    """FTPS the way the printer wants it: encrypted from the first byte, and the data line must reuse the control line's session."""
    _sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, s):
        self._sock = self.context.wrap_socket(s) if s is not None and not isinstance(s, ssl.SSLSocket) else s

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        conn = self.context.wrap_socket(conn, session=self.sock.session)
        conn.__class__ = Reused
        return conn, size


def candidates(state):
    """Where the running job's file can be: the top folder or the cache, under the job's name."""
    job, path = state.get("subtask_name") or "", state.get("gcode_file") or ""
    names = [path.rsplit("/", 1)[-1]] if path.endswith(".3mf") else []
    names += [job] if job.endswith(".3mf") else [job + ".gcode.3mf", job + ".3mf"] if job else []
    names = [n for n in dict.fromkeys(names) if "/" not in n and "\r" not in n and "\n" not in n]
    return [folder + n for n in names for folder in ("/", "/cache/")]


def plate_number(state):
    m = re.search(r"plate_(\d+)\.gcode", state.get("gcode_file") or "")
    return int(m.group(1)) if m else None


def picture_in(f, plate=None):
    """The plate's PNG in an open .3mf file, or None."""
    with zipfile.ZipFile(f) as z:
        names = z.namelist()
        if plate is None:                              # a sliced file for one plate holds that plate's G-code only
            sliced = [re.search(r"plate_(\d+)\.gcode$", n) for n in names]
            plate = next((int(m.group(1)) for m in sliced if m), 1)
        name = "Metadata/plate_%d.png" % plate
        if name not in names or z.getinfo(name).file_size > MAX_PICTURE:
            return None
        png = z.read(name)
        return png if png.startswith(b"\x89PNG") else None


def plate_picture(config, state, port=990):
    ftp = Ftps(context=tls(), timeout=20)
    try:
        ftp.connect(config["host"], port)
        ftp.login("bblp", config["access_code"])
        ftp.prot_p()
        for path in candidates(state):
            with tempfile.TemporaryFile() as f:
                def keep(part, f=f):
                    if f.tell() + len(part) > MAX_FILE:
                        raise ValueError("that file is too big")
                    f.write(part)
                try:
                    ftp.retrbinary("RETR " + path, keep)
                    return picture_in(f, plate_number(state))
                except (ftplib.error_perm, zipfile.BadZipFile, ValueError):
                    continue
        return None
    finally:
        ftp.close()
