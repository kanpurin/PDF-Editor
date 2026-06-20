const state = {
  sessionId: null,
  files: [],
  originalPages: [],
  pages: [],
  shelfPages: [],
  selectedUids: new Set(),
  activeList: "pages",
  lastSelectedIndex: -1,
  dragged: null,
  nextPageUid: 1,
  undoStack: [],
  redoStack: [],
};

const HISTORY_LIMIT = 80;

const fileInput = document.querySelector("#fileInput");
const uploadBox = document.querySelector("#uploadBox");
const fileList = document.querySelector("#fileList");
const pageList = document.querySelector("#pageList");
const shelfList = document.querySelector("#shelfList");
const outputZone = document.querySelector("#outputZone");
const shelfZone = document.querySelector("#shelfZone");
const pageTemplate = document.querySelector("#pageTemplate");
const statusText = document.querySelector("#statusText");
const pageCountText = document.querySelector("#pageCountText");
const shelfCountText = document.querySelector("#shelfCountText");
const downloadLink = document.querySelector("#downloadLink");
const outputNameInput = document.querySelector("#outputNameInput");
const exportButton = document.querySelector("#exportButton");
const resetButton = document.querySelector("#resetButton");
const undoButton = document.querySelector("#undoButton");
const redoButton = document.querySelector("#redoButton");
const moveUpButton = document.querySelector("#moveUpButton");
const moveDownButton = document.querySelector("#moveDownButton");
const rotateLeftButton = document.querySelector("#rotateLeftButton");
const rotateRightButton = document.querySelector("#rotateRightButton");
const toggleShelfButton = document.querySelector("#toggleShelfButton");
const rotateAllLeftButton = document.querySelector("#rotateAllLeftButton");
const rotateAllRightButton = document.querySelector("#rotateAllRightButton");
const contextMenu = createContextMenu();

fileInput.addEventListener("change", () => {
  if (fileInput.files.length) {
    uploadFiles(fileInput.files);
  }
});

exportButton.addEventListener("click", exportPdf);
resetButton.addEventListener("click", resetPages);
undoButton.addEventListener("click", undo);
redoButton.addEventListener("click", redo);
moveUpButton.addEventListener("click", () => moveSelected(-1));
moveDownButton.addEventListener("click", () => moveSelected(1));
rotateLeftButton.addEventListener("click", () => rotateSelected(-90));
rotateRightButton.addEventListener("click", () => rotateSelected(90));
toggleShelfButton.addEventListener("click", toggleSelectedShelf);
rotateAllLeftButton.addEventListener("click", () => rotateAll(-90));
rotateAllRightButton.addEventListener("click", () => rotateAll(90));

document.addEventListener("click", hideContextMenu);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    hideContextMenu();
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
    event.preventDefault();
    if (event.shiftKey) {
      redo();
    } else {
      undo();
    }
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "y") {
    event.preventDefault();
    redo();
  }
});
window.addEventListener("resize", hideContextMenu);
window.addEventListener("scroll", hideContextMenu, true);

bindFileDrop(uploadBox);
bindPageDropZone(outputZone, "pages");
bindPageDropZone(shelfZone, "shelf");

async function uploadFiles(files) {
  const pdfFiles = [...files].filter((file) => {
    return file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  });

  if (!pdfFiles.length) {
    setStatus("Choose or drop at least one PDF file.", true);
    return;
  }

  setBusy(true, "Loading PDFs...");
  hideDownload();

  const formData = new FormData();
  if (state.sessionId) {
    formData.append("sessionId", state.sessionId);
  }
  pdfFiles.forEach((file) => formData.append("files", file));

  try {
    const response = await fetch("/api/upload", {
      method: "POST",
      body: formData,
    });
    const payload = await readJson(response);
    const newPages = assignPageUids(clonePages(payload.pages));

    remember();
    state.sessionId = payload.sessionId;
    state.files = state.files.concat(payload.files);
    state.originalPages = state.originalPages.concat(clonePages(newPages));
    state.pages = state.pages.concat(clonePages(newPages));
    selectOnly(newPages[0].uid, "pages", state.pages.length - newPages.length);

    setStatus(`${payload.files.length} PDF added. ${state.pages.length} pages are in export.`);
    render();
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
    fileInput.value = "";
  }
}

async function exportPdf() {
  if (!state.pages.length) {
    setStatus("Move at least one image into Export pages before saving.", true);
    return;
  }

  setBusy(true, "Creating PDF...");
  hideDownload();

  try {
    const response = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sessionId: state.sessionId,
        pages: state.pages,
        outputName: outputNameInput.value,
      }),
    });
    const payload = await readJson(response);

    downloadLink.href = payload.downloadUrl;
    downloadLink.hidden = false;
    setStatus(`${payload.pageCount} page PDF created.`);
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function readJson(response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error || "The request failed.");
  }
  return payload;
}

function render() {
  renderFiles();
  renderPageList(pageList, "pages");
  renderPageList(shelfList, "shelf");
  renderCounts();
  updateButtons();
}

function renderFiles() {
  fileList.replaceChildren();
  state.files.forEach((file) => {
    const item = document.createElement("li");
    item.innerHTML = `
      <span class="file-name"></span>
      <span class="file-pages"></span>
    `;
    item.querySelector(".file-name").textContent = file.fileName;
    item.querySelector(".file-pages").textContent = `${file.pageCount} pages`;
    fileList.append(item);
  });
}

function renderPageList(listElement, listName) {
  const pages = getList(listName);
  listElement.replaceChildren();

  if (!pages.length) {
    const empty = document.createElement("li");
    empty.className = "empty-row";
    empty.textContent = listName === "pages"
      ? "Drop images here."
      : "Drag images here to remove them from the export.";
    listElement.append(empty);
    return;
  }

  pages.forEach((page, index) => {
    const node = pageTemplate.content.firstElementChild.cloneNode(true);
    node.dataset.list = listName;
    node.dataset.index = String(index);
    node.dataset.uid = page.uid;
    node.title = `${page.fileName} / source page ${page.pageNumber}`;
    node.classList.toggle("selected", state.selectedUids.has(page.uid));

    const image = node.querySelector(".page-thumb");
    image.src = getThumbnailUrl(page);
    image.alt = "";
    image.style.transform = `rotate(${page.rotation || 0}deg)`;
    image.draggable = false;
    image.addEventListener("error", () => {
      node.classList.add("thumb-error");
      node.querySelector(".thumb-frame").dataset.error = "Image failed";
    });

    node.querySelector(".page-badge").textContent = String(index + 1);
    node.addEventListener("click", (event) => selectPage(listName, index, event));
    node.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      openContextMenu(listName, index, event.clientX, event.clientY);
    });
    bindPageDrag(node, listName, index);
    listElement.append(node);
  });
}

function renderCounts() {
  pageCountText.textContent = `${state.pages.length} pages in export`;
  shelfCountText.textContent = `${state.shelfPages.length} pages outside export`;
}

function updateButtons() {
  const selectedPages = getSelectedPagesInActiveList();
  const selectedCount = state.selectedUids.size;
  const activeList = getList(state.activeList);
  const selectedPage = getSingleSelectedPage();

  exportButton.disabled = !state.pages.length;
  resetButton.disabled = !state.originalPages.length;
  undoButton.disabled = !state.undoStack.length;
  redoButton.disabled = !state.redoStack.length;
  moveUpButton.disabled = !selectedPage || state.lastSelectedIndex <= 0;
  moveDownButton.disabled = !selectedPage || state.lastSelectedIndex >= activeList.length - 1;
  rotateLeftButton.disabled = !selectedCount;
  rotateRightButton.disabled = !selectedCount;
  toggleShelfButton.disabled = !selectedPages.length;
  toggleShelfButton.textContent = state.activeList === "shelf" ? "Restore" : "Remove";
  rotateAllLeftButton.disabled = !state.pages.length;
  rotateAllRightButton.disabled = !state.pages.length;
}

function selectPage(listName, index, event = null) {
  const pages = getList(listName);
  const page = pages[index];
  if (!page) {
    return;
  }

  const multi = Boolean(event && (event.ctrlKey || event.metaKey));
  const range = Boolean(event && event.shiftKey && state.activeList === listName && state.lastSelectedIndex >= 0);

  if (range) {
    state.selectedUids.clear();
    const start = Math.min(state.lastSelectedIndex, index);
    const end = Math.max(state.lastSelectedIndex, index);
    for (let i = start; i <= end; i += 1) {
      state.selectedUids.add(pages[i].uid);
    }
  } else if (multi) {
    if (state.selectedUids.has(page.uid)) {
      state.selectedUids.delete(page.uid);
    } else {
      state.selectedUids.add(page.uid);
    }
  } else {
    selectOnly(page.uid, listName, index);
    render();
    return;
  }

  state.activeList = listName;
  state.lastSelectedIndex = index;
  render();
}

function selectOnly(uid, listName, index) {
  state.selectedUids = new Set([uid]);
  state.activeList = listName;
  state.lastSelectedIndex = index;
}

function moveSelected(offset) {
  const selectedPage = getSingleSelectedPage();
  if (!selectedPage) {
    return;
  }
  moveWithin(state.activeList, state.lastSelectedIndex, offset);
}

function rotateSelected(amount) {
  if (!state.selectedUids.size) {
    return;
  }
  remember();
  rotateSelectedInList(state.pages, amount);
  rotateSelectedInList(state.shelfPages, amount);
  hideDownload();
  render();
}

function rotateSelectedInList(pages, amount) {
  pages.forEach((page) => {
    if (state.selectedUids.has(page.uid)) {
      page.rotation = normalizeRotation(page.rotation + amount);
    }
  });
}

function toggleSelectedShelf() {
  const sourceListName = state.activeList;
  const sourceList = getList(sourceListName);
  const movingPages = sourceList.filter((page) => state.selectedUids.has(page.uid));
  if (!movingPages.length) {
    return;
  }

  remember();
  const targetListName = sourceListName === "shelf" ? "pages" : "shelf";
  const targetList = getList(targetListName);
  const movingUids = new Set(movingPages.map((page) => page.uid));
  const remaining = sourceList.filter((page) => !movingUids.has(page.uid));

  if (sourceListName === "shelf") {
    state.shelfPages = remaining;
  } else {
    state.pages = remaining;
  }
  targetList.push(...movingPages);
  state.activeList = targetListName;
  state.lastSelectedIndex = targetList.length - movingPages.length;
  state.selectedUids = new Set(movingPages.map((page) => page.uid));
  hideDownload();
  render();
}

function createContextMenu() {
  const menu = document.createElement("div");
  menu.id = "pageContextMenu";
  menu.className = "context-menu";
  menu.hidden = true;
  menu.setAttribute("role", "menu");
  document.body.append(menu);
  return menu;
}

function openContextMenu(listName, index, x, y) {
  const page = getList(listName)[index];
  if (!page) {
    return;
  }
  if (!state.selectedUids.has(page.uid)) {
    selectOnly(page.uid, listName, index);
    render();
  } else {
    state.activeList = listName;
    state.lastSelectedIndex = index;
    render();
  }

  const selectedLabel = state.selectedUids.size > 1 ? " selected" : "";
  contextMenu.replaceChildren();
  addContextMenuItem(`Rotate left${selectedLabel}`, () => rotateSelected(-90));
  addContextMenuItem(`Rotate right${selectedLabel}`, () => rotateSelected(90));
  addContextMenuSeparator();
  addContextMenuItem("Move up", () => moveSelected(-1), !getSingleSelectedPage() || state.lastSelectedIndex <= 0);
  addContextMenuItem("Move down", () => moveSelected(1), !getSingleSelectedPage() || state.lastSelectedIndex >= getList(state.activeList).length - 1);
  addContextMenuSeparator();
  addContextMenuItem(
    state.activeList === "shelf" ? `Restore${selectedLabel}` : `Remove${selectedLabel}`,
    () => toggleSelectedShelf(),
    !getSelectedPagesInActiveList().length,
    state.activeList === "shelf" ? "" : "danger"
  );

  contextMenu.hidden = false;
  const menuWidth = contextMenu.offsetWidth;
  const menuHeight = contextMenu.offsetHeight;
  const left = Math.min(x, window.innerWidth - menuWidth - 8);
  const top = Math.min(y, window.innerHeight - menuHeight - 8);
  contextMenu.style.left = `${Math.max(8, left)}px`;
  contextMenu.style.top = `${Math.max(8, top)}px`;
}

function addContextMenuItem(label, handler, disabled = false, extraClass = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.disabled = disabled;
  button.className = extraClass;
  button.setAttribute("role", "menuitem");
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    hideContextMenu();
    handler();
  });
  contextMenu.append(button);
}

function addContextMenuSeparator() {
  const separator = document.createElement("div");
  separator.className = "context-menu-separator";
  contextMenu.append(separator);
}

function hideContextMenu() {
  contextMenu.hidden = true;
}

function moveWithin(listName, index, offset) {
  const pages = getList(listName);
  const target = index + offset;
  if (target < 0 || target >= pages.length) {
    return;
  }
  remember();
  const [page] = pages.splice(index, 1);
  pages.splice(target, 0, page);
  state.activeList = listName;
  state.lastSelectedIndex = target;
  state.selectedUids = new Set([page.uid]);
  hideDownload();
  render();
}

function rotateAll(amount) {
  if (!state.pages.length) {
    return;
  }
  remember();
  state.pages = state.pages.map((page) => ({
    ...page,
    rotation: normalizeRotation(page.rotation + amount),
  }));
  hideDownload();
  render();
}

function resetPages() {
  if (!state.originalPages.length) {
    return;
  }
  remember();
  state.pages = clonePages(state.originalPages);
  state.shelfPages = [];
  const firstPage = state.pages[0];
  state.selectedUids = firstPage ? new Set([firstPage.uid]) : new Set();
  state.activeList = "pages";
  state.lastSelectedIndex = firstPage ? 0 : -1;
  hideDownload();
  setStatus("Workspace reset.");
  render();
}

function undo() {
  if (!state.undoStack.length) {
    return;
  }
  state.redoStack.push(snapshot());
  restoreSnapshot(state.undoStack.pop());
  hideDownload();
  render();
}

function redo() {
  if (!state.redoStack.length) {
    return;
  }
  state.undoStack.push(snapshot());
  restoreSnapshot(state.redoStack.pop());
  hideDownload();
  render();
}

function remember() {
  state.undoStack.push(snapshot());
  if (state.undoStack.length > HISTORY_LIMIT) {
    state.undoStack.shift();
  }
  state.redoStack = [];
}

function snapshot() {
  return {
    sessionId: state.sessionId,
    files: clonePages(state.files),
    originalPages: clonePages(state.originalPages),
    pages: clonePages(state.pages),
    shelfPages: clonePages(state.shelfPages),
    selectedUids: [...state.selectedUids],
    activeList: state.activeList,
    lastSelectedIndex: state.lastSelectedIndex,
    nextPageUid: state.nextPageUid,
  };
}

function restoreSnapshot(saved) {
  state.sessionId = saved.sessionId;
  state.files = clonePages(saved.files || []);
  state.originalPages = clonePages(saved.originalPages || []);
  state.pages = clonePages(saved.pages);
  state.shelfPages = clonePages(saved.shelfPages);
  state.selectedUids = new Set(saved.selectedUids);
  state.activeList = saved.activeList;
  state.lastSelectedIndex = saved.lastSelectedIndex;
  state.nextPageUid = saved.nextPageUid || state.nextPageUid;
}

function bindFileDrop(element) {
  ["dragenter", "dragover"].forEach((eventName) => {
    element.addEventListener(eventName, (event) => {
      event.preventDefault();
      element.classList.add("drag-over");
    });
  });

  ["dragleave", "drop"].forEach((eventName) => {
    element.addEventListener(eventName, () => {
      element.classList.remove("drag-over");
    });
  });

  element.addEventListener("drop", (event) => {
    event.preventDefault();
    if (event.dataTransfer.files.length) {
      uploadFiles(event.dataTransfer.files);
    }
  });
}

function bindPageDrag(node, listName, index) {
  node.addEventListener("dragstart", (event) => {
    hideContextMenu();
    const page = getList(listName)[index];
    if (!page) {
      return;
    }
    if (!state.selectedUids.has(page.uid)) {
      selectOnly(page.uid, listName, index);
      render();
    }
    state.dragged = {
      uid: page.uid,
      committed: false,
    };
    node.classList.add("dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", page.uid);
  });

  node.addEventListener("dragend", () => {
    const shouldRestore = state.dragged && !state.dragged.committed;
    state.dragged = null;
    node.classList.remove("dragging");
    outputZone.classList.remove("drag-over");
    shelfZone.classList.remove("drag-over");
    if (shouldRestore) {
      render();
    }
  });
}

function bindPageDropZone(element, listName) {
  element.addEventListener("dragover", (event) => {
    if (!state.dragged) {
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    element.classList.add("drag-over");
    previewDragOrder(event, listName);
  });

  element.addEventListener("dragleave", () => {
    element.classList.remove("drag-over");
  });

  element.addEventListener("drop", (event) => {
    if (!state.dragged) {
      return;
    }
    event.preventDefault();
    element.classList.remove("drag-over");
    commitPreviewOrder();
  });
}

function previewDragOrder(event, targetListName) {
  const draggingNode = document.querySelector(".page-card.dragging");
  if (!draggingNode) {
    return;
  }

  const targetList = targetListName === "shelf" ? shelfList : pageList;
  const emptyRow = targetList.querySelector(".empty-row");
  if (emptyRow) {
    emptyRow.remove();
  }

  draggingNode.dataset.list = targetListName;
  const afterElement = getDragAfterElement(targetList, event.clientX, event.clientY);
  if (afterElement) {
    targetList.insertBefore(draggingNode, afterElement);
  } else {
    targetList.appendChild(draggingNode);
  }
}

function getDragAfterElement(container, x, y) {
  const cards = [...container.querySelectorAll(".page-card:not(.dragging)")];
  return cards.reduce(
    (closest, card) => {
      const box = card.getBoundingClientRect();
      const verticalOffset = y - box.top - box.height / 2;
      const horizontalOffset = x - box.left - box.width / 2;
      const distance = Math.hypot(horizontalOffset, verticalOffset);
      const isBefore = verticalOffset < 0 || (
        Math.abs(verticalOffset) < box.height / 2 && horizontalOffset < 0
      );
      if (isBefore && distance < closest.distance) {
        return { distance, element: card };
      }
      return closest;
    },
    { distance: Number.POSITIVE_INFINITY, element: null }
  ).element;
}

function commitPreviewOrder() {
  const draggedUid = state.dragged ? state.dragged.uid : null;
  const allPages = new Map(
    state.pages.concat(state.shelfPages).map((page) => [page.uid, page])
  );
  remember();
  state.pages = collectPagesFromDom(pageList, allPages);
  state.shelfPages = collectPagesFromDom(shelfList, allPages);

  if (draggedUid) {
    const selectedInPages = state.pages.findIndex((page) => page.uid === draggedUid);
    if (selectedInPages >= 0) {
      state.activeList = "pages";
      state.lastSelectedIndex = selectedInPages;
    } else {
      state.activeList = "shelf";
      state.lastSelectedIndex = state.shelfPages.findIndex((page) => page.uid === draggedUid);
    }
    state.selectedUids = new Set([draggedUid]);
    state.dragged.committed = true;
  }

  hideDownload();
  render();
}

function collectPagesFromDom(listElement, allPages) {
  return [...listElement.querySelectorAll(".page-card")]
    .map((node) => allPages.get(node.dataset.uid))
    .filter(Boolean);
}

function getList(listName) {
  return listName === "shelf" ? state.shelfPages : state.pages;
}

function getSingleSelectedPage() {
  if (state.selectedUids.size !== 1) {
    return null;
  }
  const uid = [...state.selectedUids][0];
  return getList(state.activeList).find((page) => page.uid === uid) || null;
}

function getSelectedPagesInActiveList() {
  return getList(state.activeList).filter((page) => state.selectedUids.has(page.uid));
}

function getThumbnailUrl(page) {
  if (page.thumbnailUrl) {
    return page.thumbnailUrl;
  }
  if (!state.sessionId || !page.fileId || !page.pageNumber) {
    return "";
  }
  return `/thumb?session=${state.sessionId}&file=${page.fileId}&page=${page.pageNumber}`;
}

function normalizeRotation(value) {
  return ((value % 360) + 360) % 360;
}

function clonePages(pages) {
  return pages.map((page) => ({ ...page }));
}

function assignPageUids(pages) {
  return pages.map((page) => ({
    ...page,
    uid: page.uid || `page_${state.nextPageUid++}`,
  }));
}

function setBusy(isBusy, message = "") {
  if (message) {
    setStatus(message);
  }
  exportButton.disabled = isBusy || !state.pages.length;
  resetButton.disabled = isBusy || !state.originalPages.length;
  undoButton.disabled = true;
  redoButton.disabled = true;
  moveUpButton.disabled = true;
  moveDownButton.disabled = true;
  rotateLeftButton.disabled = true;
  rotateRightButton.disabled = true;
  toggleShelfButton.disabled = true;
  rotateAllLeftButton.disabled = isBusy || !state.pages.length;
  rotateAllRightButton.disabled = isBusy || !state.pages.length;
  fileInput.disabled = isBusy;
}

function setStatus(message, isError = false) {
  statusText.textContent = message;
  statusText.classList.toggle("error", isError);
}

function hideDownload() {
  downloadLink.hidden = true;
  downloadLink.removeAttribute("href");
}
