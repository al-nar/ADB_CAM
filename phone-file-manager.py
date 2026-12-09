#!/usr/bin/env python3
import json
import os
import pathlib
import socket
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk


CONTROL_SOCKET = os.environ.get(
    "CAMREC_CAMERA_CONTROL_SOCKET",
    str(pathlib.Path(
        os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/camrec-{os.getuid()}"
    ) / "camrec-camera.sock"),
)
MAX_RESPONSE_SIZE = 4 * 1024 * 1024


def request_receiver(request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(1800)
        connection.connect(CONTROL_SOCKET)
        connection.sendall((json.dumps(request) + "\n").encode("utf-8"))
        with connection.makefile("rb") as response:
            line = response.readline(MAX_RESPONSE_SIZE + 1)
    if not line or len(line) > MAX_RESPONSE_SIZE or not line.endswith(b"\n"):
        raise RuntimeError("The CAM_REC desktop receiver returned an incomplete response.")
    result = json.loads(line)
    if not result.get("ok", False):
        raise RuntimeError(result.get("error", "Phone file operation failed."))
    return result


class PhoneFileManager:
    def __init__(self, root):
        self.root = root
        self.root.title("CAM_REC Phone Files")
        self.root.geometry("940x620")
        self.root.minsize(720, 440)
        self.devices = []
        self.folder_stack = [(None, "Shared storage")]
        self.next_offset = 0
        self.has_more = False
        self.clipboard_item = None

        style = ttk.Style(root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Treeview", rowheight=27, font=("Sans", 10))
        style.configure("Treeview.Heading", font=("Sans", 10, "bold"))

        top = ttk.Frame(root, padding=(12, 12, 12, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Connected phone", font=("Sans", 10, "bold")).pack(side="left")
        self.device_choice = tk.StringVar()
        self.device_box = ttk.Combobox(
            top, textvariable=self.device_choice, state="readonly", width=34
        )
        self.device_box.pack(side="left", padx=(8, 8))
        self.device_box.bind("<<ComboboxSelected>>", self.on_device_changed)
        ttk.Button(top, text="Refresh phones", command=self.refresh_devices).pack(side="left")
        ttk.Button(top, text="Device info", command=self.show_device_info).pack(side="right")

        toolbar = ttk.Frame(root, padding=(12, 0, 12, 8))
        toolbar.pack(fill="x")
        self.up_button = ttk.Button(toolbar, text="Up", command=self.go_up)
        self.up_button.pack(side="left", padx=(0, 5))
        ttk.Button(toolbar, text="New folder", command=self.create_folder).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Upload", command=self.upload).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Download", command=self.download).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Rename", command=self.rename).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Delete", command=self.delete).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Copy", command=lambda: self.set_clipboard("copy")).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Move", command=lambda: self.set_clipboard("move")).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Paste here", command=self.paste).pack(side="left", padx=5)

        self.location = tk.StringVar(value="Connect a phone and grant shared-folder access in CAM_REC.")
        ttk.Label(root, textvariable=self.location, padding=(14, 2, 14, 8)).pack(fill="x")
        body = ttk.Frame(root, padding=(12, 0, 12, 8))
        body.pack(fill="both", expand=True)
        columns = ("kind", "size", "modified")
        self.tree = ttk.Treeview(body, columns=columns, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Name", anchor="w")
        self.tree.heading("kind", text="Type", anchor="w")
        self.tree.heading("size", text="Size", anchor="e")
        self.tree.heading("modified", text="Modified", anchor="w")
        self.tree.column("#0", width=440)
        self.tree.column("kind", width=130)
        self.tree.column("size", width=110, anchor="e")
        self.tree.column("modified", width=180)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<Double-1>", self.open_selection)

        bottom = ttk.Frame(root, padding=(12, 0, 12, 12))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Load more", command=self.load_more).pack(side="right")
        self.status = tk.StringVar(value="Android shared storage only; Android private/system files are not accessible.")
        ttk.Label(bottom, textvariable=self.status).pack(side="left", fill="x", expand=True)
        self.refresh_devices()

    def selected_device(self):
        index = self.device_box.current()
        if index < 0 or index >= len(self.devices):
            raise RuntimeError("Connect a phone with CAM_REC standby first.")
        return self.devices[index]

    def current_folder_id(self):
        return self.folder_stack[-1][0]

    def run_async(self, request, on_success, busy="Working…"):
        self.status.set(busy)

        def worker():
            try:
                result = request_receiver(request)
                self.root.after(0, lambda: on_success(result))
            except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
                message = str(error)
                self.root.after(0, lambda: self.show_error(message))

        threading.Thread(target=worker, daemon=True).start()

    def show_error(self, message):
        self.status.set(message)
        messagebox.showerror("CAM_REC Phone Files", message, parent=self.root)

    def refresh_devices(self):
        def worker():
            try:
                result = request_receiver({"action": "list"})
                self.root.after(0, lambda: self.set_devices(result.get("devices", [])))
            except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
                message = str(error)
                self.root.after(0, lambda: self.status.set(message))

        threading.Thread(target=worker, daemon=True).start()

    def set_devices(self, devices):
        previous = self.device_box.current()
        self.devices = devices
        self.device_box["values"] = [
            f'{item.get("model", "Android phone")} · {item["id"][:8]}'
            for item in devices
        ]
        if not devices:
            self.device_choice.set("")
            self.status.set("No phone connected in CAM_REC standby.")
            return
        index = min(previous, len(devices) - 1) if previous >= 0 else 0
        self.device_box.current(index)
        self.load_root()

    def on_device_changed(self, _event=None):
        self.folder_stack = [(None, "Shared storage")]
        self.load_root()

    def load_root(self):
        request = {
            "action": "files",
            "operation": "list",
            "deviceId": self.devices[self.device_box.current()]["id"],
        }
        self.load_folder(request, reset=True)

    def load_folder(self, request, reset=False):
        def show(result):
            if reset:
                self.tree.delete(*self.tree.get_children())
                root_id = result.get("rootId")
                self.folder_stack[0] = (root_id, "Shared storage")
                self.next_offset = 0
            for item in result.get("entries", []):
                is_dir = item.get("directory", False)
                size = self.format_size(item.get("size", -1))
                modified = self.format_time(item.get("modified", 0))
                self.tree.insert(
                    "", "end", iid=item["id"],
                    text=("▸ " if is_dir else "  ") + item.get("name", "(unnamed)"),
                    values=("Folder" if is_dir else item.get("mime", "File"), size, modified),
                    tags=("folder" if is_dir else "file",),
                )
                self._item_data[item["id"]] = item
            self.next_offset = result.get("nextOffset", self.next_offset)
            self.has_more = result.get("hasMore", False)
            self.location.set("/" + "/".join(name for _, name in self.folder_stack[1:]))
            self.status.set("Shared storage · changes apply directly to the phone.")

        self._item_data = {} if reset else getattr(self, "_item_data", {})
        self.run_async(request, show, "Loading phone files…")

    @staticmethod
    def format_size(value):
        if value is None or value < 0:
            return "—"
        size = float(value)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if size < 1024 or unit == "TB":
                return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
            size /= 1024
        return "—"

    @staticmethod
    def format_time(timestamp):
        if not timestamp:
            return "—"
        import datetime
        return datetime.datetime.fromtimestamp(timestamp / 1000).strftime("%Y-%m-%d %H:%M")

    def current_listing_request(self, offset=0):
        request = {
            "action": "files",
            "operation": "list",
            "deviceId": self.selected_device()["id"],
            "parentId": self.current_folder_id(),
            "offset": offset,
        }
        return request

    def selected_item(self):
        selection = self.tree.selection()
        if not selection:
            raise RuntimeError("Select a phone file or folder first.")
        item = self._item_data.get(selection[0])
        if not item:
            raise RuntimeError("Refresh the phone folder and select the item again.")
        return item

    def open_selection(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        item = self._item_data.get(selection[0])
        if item and item.get("directory"):
            self.folder_stack.append((item["id"], item.get("name", "Folder")))
            self._item_data = {}
            self.tree.delete(*self.tree.get_children())
            self.load_folder(self.current_listing_request(), reset=True)

    def go_up(self):
        if len(self.folder_stack) > 1:
            self.folder_stack.pop()
            self._item_data = {}
            self.tree.delete(*self.tree.get_children())
            self.load_folder(self.current_listing_request(), reset=True)

    def load_more(self):
        if not self.has_more:
            return
        self.load_folder(self.current_listing_request(self.next_offset), reset=False)

    def create_folder(self):
        name = simpledialog.askstring("New folder", "Folder name:", parent=self.root)
        if not name:
            return
        self.run_async({
            "action": "files", "operation": "mkdir",
            "deviceId": self.selected_device()["id"],
            "parentId": self.current_folder_id(), "name": name,
        }, lambda _result: self.reload_current(), "Creating folder…")

    def upload(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a file to send to the phone")
        if not path:
            return
        self.run_async({
            "action": "files", "operation": "upload",
            "deviceId": self.selected_device()["id"],
            "parentId": self.current_folder_id(), "localPath": path,
        }, lambda result: self.operation_done("Uploaded " + result.get("name", pathlib.Path(path).name)),
           "Sending file to phone…")

    def download(self):
        try:
            item = self.selected_item()
            if item.get("directory"):
                raise RuntimeError("Select a file, not a folder, to download.")
            path = filedialog.asksaveasfilename(
                parent=self.root, initialfile=item.get("name", "phone-file"),
                title="Save phone file to this computer",
            )
            if not path:
                return
            overwrite = False
            if pathlib.Path(path).exists():
                overwrite = messagebox.askyesno(
                    "Replace file?", f"{pathlib.Path(path).name} already exists. Replace it?",
                    parent=self.root,
                )
                if not overwrite:
                    return
            self.run_async({
                "action": "files", "operation": "download",
                "deviceId": self.selected_device()["id"],
                "documentId": item["id"], "localPath": path, "overwrite": overwrite,
            }, lambda result: self.operation_done("Downloaded " + result.get("name", item["name"])),
               "Receiving file from phone…")
        except RuntimeError as error:
            self.show_error(str(error))

    def delete(self):
        try:
            item = self.selected_item()
            if not messagebox.askyesno(
                "Delete phone item?", f"Delete {item.get('name', 'this item')} from the phone?",
                parent=self.root,
            ):
                return
            self.run_async({
                "action": "files", "operation": "delete",
                "deviceId": self.selected_device()["id"],
                "documentId": item["id"],
            }, lambda _result: self.operation_done("Deleted " + item["name"]),
               "Deleting phone item…")
        except RuntimeError as error:
            self.show_error(str(error))

    def rename(self):
        try:
            item = self.selected_item()
            name = simpledialog.askstring(
                "Rename", "New name:", initialvalue=item.get("name", ""), parent=self.root
            )
            if not name:
                return
            self.run_async({
                "action": "files", "operation": "rename",
                "deviceId": self.selected_device()["id"],
                "documentId": item["id"], "name": name,
            }, lambda _result: self.operation_done("Renamed phone item."),
               "Renaming phone item…")
        except RuntimeError as error:
            self.show_error(str(error))

    def set_clipboard(self, operation):
        try:
            item = self.selected_item()
            self.clipboard_item = {
                "operation": operation,
                "documentId": item["id"],
                "sourceParentId": self.current_folder_id(),
                "name": item.get("name", "item"),
            }
            self.status.set(f'{operation.title()} ready: navigate to a destination and choose "Paste here".')
        except RuntimeError as error:
            self.show_error(str(error))

    def paste(self):
        if self.clipboard_item is None:
            self.status.set("Choose a phone item and click Copy or Move first.")
            return
        item = self.clipboard_item
        if not messagebox.askyesno(
            item["operation"].title() + " phone item?",
            f'{item["operation"].title()} {item["name"]} into this folder?',
            parent=self.root,
        ):
            return
        self.run_async({
            "action": "files",
            "operation": item["operation"],
            "deviceId": self.selected_device()["id"],
            "documentId": item["documentId"],
            "sourceParentId": item["sourceParentId"],
            "destinationParentId": self.current_folder_id(),
        }, lambda _result: self.operation_done(item["operation"].title() + " complete."),
           item["operation"].title() + " phone item…")
        if item["operation"] == "move":
            self.clipboard_item = None

    def show_device_info(self):
        try:
            device_id = self.selected_device()["id"]
        except RuntimeError as error:
            self.show_error(str(error))
            return

        def show(info):
            fields = (
                ("Manufacturer", "manufacturer"), ("Model", "model"),
                ("Android", "android"), ("API level", "sdk"),
                ("Display", "resolution"), ("Density", "density"),
                ("Storage total", "storageTotal"),
                ("Storage available", "storageAvailable"),
                ("Battery", "battery"), ("Battery state", "batteryState"),
                ("Network", "network"),
            )
            lines = [f"{label}: {info.get(key, '—')}" for label, key in fields]
            messagebox.showinfo("Phone device information", "\n".join(lines), parent=self.root)
            self.status.set("Device information refreshed.")

        self.run_async({
            "action": "files", "operation": "info", "deviceId": device_id,
        }, show, "Reading phone information…")

    def reload_current(self):
        self._item_data = {}
        self.tree.delete(*self.tree.get_children())
        self.load_folder(self.current_listing_request(), reset=True)

    def operation_done(self, message):
        self.status.set(message)
        self.reload_current()


def main():
    root = tk.Tk()
    PhoneFileManager(root)
    root.mainloop()


if __name__ == "__main__":
    main()
