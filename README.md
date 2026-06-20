# PDF Editor

A local Python web app for editing PDFs in the browser. It renders every page as an image card, then lets you drag pages in and out of the export, reorder pages, rotate pages, merge multiple PDFs, and download a new PDF.

## Features

- Add multiple PDFs at once.
- Drop more PDFs into the upload area later without replacing the current workspace.
- Render all pages as draggable image cards.
- Drag pages within the export list to reorder them.
- Drag pages from Export pages to Removed pages to keep them out of the output.
- Drag pages from Removed pages back into Export pages.
- Rotate individual pages or all exported pages.

## Start

Open PowerShell in this folder and run:

```powershell
.\run.ps1
```

Then open:

```text
http://127.0.0.1:8000
```

With a normal Python install:

```powershell
python -m pip install -r requirements.txt
python server.py
```

## Temporary Files

Uploaded source PDFs and exported PDFs are stored under `work/`. Stop the server and delete `work/` when you no longer need them.
