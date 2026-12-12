"""Shared CAM_REC window branding."""


def add_brand_watermark(root):
    import tkinter as tk

    watermark = tk.Label(
        root,
        text="@al-bert",
        font=("Segoe UI", 8, "bold"),
        fg="#8a9ba3",
        bg="#121d27",
        padx=5,
        pady=2,
        bd=0,
        highlightthickness=0,
    )
    watermark.place(relx=1.0, rely=1.0, x=-8, y=-7, anchor="se")
    root.bind("<Configure>", lambda _event: watermark.lift(), add="+")
    return watermark
