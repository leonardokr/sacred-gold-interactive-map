/**
 * Motor visual e controlador do mapa interativo de Ancaria.
 */

const MAP_WIDTH = 51200;
const MAP_HEIGHT = 25600;
const TILE_SIZE = 256;

const ZOOM_LEVELS = [
  { level: 1, scale: 23 },
  { level: 4, scale: 17 },
  { level: 6, scale: 13 },
  { level: 8, scale: 9 },
  { level: 9, scale: 7 },
  { level: 10, scale: 5 },
  { level: 11, scale: 3 },
  { level: 12, scale: 1 }
];

const state = {
  viewX: 25000,
  viewY: 12000,
  zoomIdx: 2,
  isDragging: false,
  dragStartX: 0,
  dragStartY: 0,
  markersData: null,
  regionsData: null,
  activeSave: null,
  activeSaveData: null,
  liveMode: false,
  liveData: null,
  livePolling: false,
  liveHasCentered: false,
  editorData: null,
  teleportPicking: false,
  teleportTarget: null,
  fogImage: null,
  tileCache: new Map(),
  lastViewportKey: "",
  prefetchTimer: null,
  hoveredMarker: null,
  selectedMarker: null,
  completedMarkerIds: new Set(),
  activeMarkerIds: new Set(),
  questStatusById: new Map()
};

const canvas = document.getElementById("map-canvas");
const ctx = canvas.getContext("2d");
const viewport = document.getElementById("map-viewport");
const coordsDisplay = document.getElementById("map-coords");
const popup = document.getElementById("marker-popup");

function init() {
  window.addEventListener("resize", resizeCanvas);
  resizeCanvas();

  setupMouseEvents();
  setupUIEvents();
  setupUploadEvents();
  loadSaves();
  loadMarkers();
  loadRegions();
  window.setInterval(() => {
    if (state.liveMode) pollLiveStatus();
  }, 750);

  state.viewX = 25000;
  state.viewY = 12000;
  state.zoomIdx = 2;

  requestAnimationFrame(renderLoop);
}

function resizeCanvas() {
  canvas.width = viewport.clientWidth * window.devicePixelRatio;
  canvas.height = viewport.clientHeight * window.devicePixelRatio;
}

function getZoom() {
  return ZOOM_LEVELS[state.zoomIdx];
}

function worldToScreen(wx, wy) {
  const zoom = getZoom();
  const scale = 1 / zoom.scale;
  const cx = canvas.width / (2 * window.devicePixelRatio);
  const cy = canvas.height / (2 * window.devicePixelRatio);

  const sx = cx + (wx - state.viewX) * scale;
  const sy = cy + (wy - state.viewY) * scale;
  return { x: sx, y: sy };
}

function screenToWorld(sx, sy) {
  const zoom = getZoom();
  const scale = zoom.scale;
  const cx = canvas.width / (2 * window.devicePixelRatio);
  const cy = canvas.height / (2 * window.devicePixelRatio);

  const wx = state.viewX + (sx - cx) * scale;
  const wy = state.viewY + (sy - cy) * scale;
  return { x: wx, y: wy };
}

function setupMouseEvents() {
  viewport.addEventListener("mousedown", (e) => {
    if (e.target !== canvas) return;
    state.isDragging = true;
    state.dragStartX = e.clientX;
    state.dragStartY = e.clientY;
    viewport.classList.add("grabbing");
  });

  window.addEventListener("mousemove", (e) => {
    const rect = viewport.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const worldPos = screenToWorld(sx, sy);

    const boundedX = Math.round(Math.max(0, Math.min(MAP_WIDTH, worldPos.x)));
    const boundedY = Math.round(Math.max(0, Math.min(MAP_HEIGHT, worldPos.y)));
    coordsDisplay.textContent = `X: ${boundedX} | Y: ${boundedY}`;

    if (state.isDragging) {
      const zoom = getZoom();
      const dx = (e.clientX - state.dragStartX) * zoom.scale;
      const dy = (e.clientY - state.dragStartY) * zoom.scale;
      state.viewX -= dx;
      state.viewY -= dy;
      state.dragStartX = e.clientX;
      state.dragStartY = e.clientY;
      hidePopup();
    } else {
      checkMarkerHover(sx, sy);
    }
  });

  window.addEventListener("mouseup", () => {
    state.isDragging = false;
    viewport.classList.remove("grabbing");
  });

  viewport.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    const beforeWorld = screenToWorld(mouseX, mouseY);

    if (e.deltaY < 0 && state.zoomIdx < ZOOM_LEVELS.length - 1) {
      state.zoomIdx++;
    } else if (e.deltaY > 0 && state.zoomIdx > 0) {
      state.zoomIdx--;
    }

    const afterWorld = screenToWorld(mouseX, mouseY);
    state.viewX += beforeWorld.x - afterWorld.x;
    state.viewY += beforeWorld.y - afterWorld.y;
    hidePopup();
  }, { passive: false });

  canvas.addEventListener("click", (e) => {
    const rect = viewport.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    if (state.teleportPicking) {
      const point = screenToWorld(sx, sy);
      state.teleportTarget = {
        x: Math.round(Math.max(0, Math.min(MAP_WIDTH, point.x))),
        y: Math.round(Math.max(0, Math.min(MAP_HEIGHT, point.y)))
      };
      state.teleportPicking = false;
      viewport.classList.remove("teleport-picking");
      updateTeleportSummary();
      return;
    }
    const clickedMarker = getMarkerAt(sx, sy);

    if (clickedMarker) {
      showPopup(clickedMarker, e.clientX, e.clientY);
    } else {
      hidePopup();
    }
  });
}

function setupUIEvents() {
  document.getElementById("btn-zoom-in").addEventListener("click", () => {
    if (state.zoomIdx < ZOOM_LEVELS.length - 1) {
      state.zoomIdx++;
      hidePopup();
    }
  });

  document.getElementById("btn-zoom-out").addEventListener("click", () => {
    if (state.zoomIdx > 0) {
      state.zoomIdx--;
      hidePopup();
    }
  });

  document.getElementById("btn-reset-view").addEventListener("click", () => {
    state.viewX = MAP_WIDTH / 2;
    state.viewY = MAP_HEIGHT / 2;
    state.zoomIdx = 1;
    hidePopup();
  });

  document.getElementById("btn-center-player").addEventListener("click", () => {
    const source = state.liveMode ? state.liveData : state.activeSaveData;
    if (source && source.player_pos) {
      const pos = source.player_pos;
      if (pos.x > 0 && pos.y > 0) {
        state.viewX = pos.x;
        state.viewY = pos.y;
        state.zoomIdx = Math.max(state.zoomIdx, 4);
        hidePopup();
      }
    }
  });

  document.getElementById("select-save").addEventListener("change", (e) => {
    state.activeSave = e.target.value;
    state.editorData = null;
    state.teleportTarget = null;
    loadSaveData(state.activeSave);
  });

  document.getElementById("btn-refresh-save").addEventListener("click", () => {
    loadSaves();
  });

  document.getElementById("btn-open-editor").addEventListener("click", openEditor);
  document.getElementById("btn-live-mode").addEventListener("click", toggleLiveMode);
  document.getElementById("btn-close-editor").addEventListener("click", closeEditor);
  document.getElementById("btn-pick-teleport").addEventListener("click", () => {
    state.teleportPicking = true;
    viewport.classList.add("teleport-picking");
    closeEditor();
    coordsDisplay.textContent = "Clique no destino do teleporte";
  });
  document.getElementById("btn-clear-teleport").addEventListener("click", () => {
    state.teleportTarget = null;
    state.teleportPicking = false;
    viewport.classList.remove("teleport-picking");
    updateTeleportSummary();
  });
  document.getElementById("btn-export-save").addEventListener("click", exportEditedSave);
  document.getElementById("btn-save-direct").addEventListener("click", saveEditedSaveDirect);
  document.getElementById("btn-add-combat-art").addEventListener("click", addSelectedCombatArt);
  document.getElementById("btn-portals-all").addEventListener("click", () => setAllEditorPortals(true));
  document.getElementById("btn-portals-none").addEventListener("click", () => setAllEditorPortals(false));

  document.getElementById("btn-toggle-sidebar").addEventListener("click", () => {
    const sb = document.getElementById("sidebar");
    sb.classList.toggle("hidden");
  });

  document.getElementById("popup-close").addEventListener("click", () => {
    hidePopup();
  });
  document.getElementById("btn-popup-teleport").addEventListener("click", teleportToSelectedMarker);

  const searchInput = document.getElementById("input-search");
  searchInput.addEventListener("input", (e) => {
    handleSearch(e.target.value.trim());
  });
}

function setupUploadEvents() {
  const btnUpload = document.getElementById("btn-upload-save");
  const inputFile = document.getElementById("input-file-upload");

  btnUpload.addEventListener("click", () => {
    inputFile.click();
  });

  inputFile.addEventListener("change", (e) => {
    if (e.target.files && e.target.files.length > 0) {
      uploadSaveFile(e.target.files[0]);
    }
  });

  window.addEventListener("dragover", (e) => {
    e.preventDefault();
  });

  window.addEventListener("drop", (e) => {
    e.preventDefault();
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const file = e.dataTransfer.files[0];
      if (file.name.toUpperCase().endsWith(".PAK")) {
        uploadSaveFile(file);
      }
    }
  });
}

async function openEditor() {
  const panel = document.getElementById("editor-panel");
  panel.classList.remove("hidden");
  if (!state.activeSave) {
    setEditorStatus("Selecione um save primeiro.", true);
    return;
  }
  try {
    setEditorStatus("Carregando dados do save...");
    const res = await fetch(`/api/editor?file=${encodeURIComponent(state.activeSave)}`);
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `Status ${res.status}`);
    state.editorData = data;
    populateEditor(data);
    setEditorStatus(data.can_save_direct
      ? ""
      : "Save enviado: use Salvar como... e o download manual.");
  } catch (err) {
    setEditorStatus(`Erro: ${err.message}`, true);
  }
}

function closeEditor() {
  document.getElementById("editor-panel").classList.add("hidden");
}

function populateEditor(data) {
  document.getElementById("editor-source").textContent = data.file;
  document.getElementById("edit-name").value = data.name;
  document.getElementById("edit-level").value = data.level;
  document.getElementById("edit-experience").value = data.experience;
  document.getElementById("edit-gold").value = data.gold;
  document.getElementById("edit-stat-points").value = data.free_stat_points;
  document.getElementById("edit-skill-points").value = data.free_skill_points;

  const classSelect = document.getElementById("edit-class");
  classSelect.innerHTML = "";
  for (const item of data.classes) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name;
    option.selected = item.id === data.class_id;
    classSelect.appendChild(option);
  }

  const difficultySelect = document.getElementById("edit-difficulty");
  difficultySelect.innerHTML = "";
  for (const item of data.difficulties) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name;
    option.selected = item.id === data.difficulty_unlocked;
    difficultySelect.appendChild(option);
  }

  const attributes = document.getElementById("editor-attributes");
  attributes.innerHTML = "";
  for (const attr of data.attributes) {
    const label = document.createElement("label");
    label.textContent = attr.label;
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.max = "65535";
    input.value = attr.value;
    input.dataset.attribute = attr.key;
    label.appendChild(input);
    attributes.appendChild(label);
  }

  const skills = document.getElementById("editor-skills");
  skills.innerHTML = "";
  for (const skill of data.skills) {
    const row = document.createElement("div");
    row.className = "editor-row";
    const select = document.createElement("select");
    select.dataset.skillSlot = skill.slot;
    for (const optionData of data.skill_options) {
      const option = document.createElement("option");
      option.value = optionData.id;
      option.textContent = `Slot ${skill.slot + 1}: ${optionData.name}`;
      option.selected = optionData.id === skill.id;
      select.appendChild(option);
    }
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.max = "255";
    input.value = skill.level;
    input.dataset.skillLevel = skill.slot;
    row.appendChild(select);
    row.appendChild(input);
    skills.appendChild(row);
  }

  const artSelect = document.getElementById("editor-add-art-select");
  artSelect.innerHTML = "";
  for (const art of data.combat_art_options) {
    const option = document.createElement("option");
    option.value = art.id;
    option.textContent = `${art.name} (ID ${art.id})`;
    artSelect.appendChild(option);
  }

  const arts = document.getElementById("editor-combat-arts");
  arts.innerHTML = "";
  if (!data.combat_arts.length) {
    arts.dataset.empty = "true";
  }
  for (const art of data.combat_arts) {
    appendCombatArtRow(art);
  }

  const portals = document.getElementById("editor-portals");
  const portalsNote = document.getElementById("editor-portals-note");
  portals.innerHTML = "";
  portalsNote.classList.toggle("hidden", data.portals_available);
  document.getElementById("btn-portals-all").disabled = !data.portals_available;
  document.getElementById("btn-portals-none").disabled = !data.portals_available;
  for (const portal of data.portals || []) {
    const label = document.createElement("label");
    label.className = "editor-portal-toggle";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = portal.active;
    input.dataset.portalBit = portal.bit;
    const name = document.createElement("span");
    name.textContent = portal.label;
    label.appendChild(input);
    label.appendChild(name);
    portals.appendChild(label);
  }

  document.getElementById("editor-download").classList.add("hidden");
  const fogAction = document.getElementById("edit-fog-action");
  fogAction.value = "keep";
  fogAction.disabled = !data.fog_editing_available;
  const directButton = document.getElementById("btn-save-direct");
  directButton.disabled = !data.can_save_direct;
  directButton.title = data.can_save_direct
    ? "Cria um backup e salva diretamente na pasta do jogo"
    : "Disponivel somente para saves lidos diretamente da pasta do Sacred";
  updateTeleportSummary();
}

function readInteger(id) {
  const value = Number.parseInt(document.getElementById(id).value, 10);
  return Number.isFinite(value) ? value : 0;
}

function collectEditorChanges() {
  const attributes = {};
  document.querySelectorAll("[data-attribute]").forEach((input) => {
    attributes[input.dataset.attribute] = Number.parseInt(input.value, 10) || 0;
  });
  const skills = Array.from(document.querySelectorAll("[data-skill-slot]")).map((select) => ({
    slot: Number.parseInt(select.dataset.skillSlot, 10),
    id: Number.parseInt(select.value, 10),
    level: Number.parseInt(document.querySelector(`[data-skill-level="${select.dataset.skillSlot}"]`).value, 10) || 0
  }));
  const combatArts = Array.from(document.querySelectorAll("[data-art-id]")).map((input) => ({
    id: Number.parseInt(input.dataset.artId, 10),
    level: Number.parseInt(input.value, 10) || 1
  }));
  const changes = {
    name: document.getElementById("edit-name").value,
    class_id: readInteger("edit-class"),
    level: readInteger("edit-level"),
    experience: readInteger("edit-experience"),
    gold: readInteger("edit-gold"),
    free_stat_points: readInteger("edit-stat-points"),
    free_skill_points: readInteger("edit-skill-points"),
    difficulty_unlocked: readInteger("edit-difficulty"),
    attributes,
    skills,
    combat_arts: combatArts
  };
  changes.fog_action = document.getElementById("edit-fog-action").value;
  if (state.editorData?.portals_available) {
    changes.portal_bits = Array.from(document.querySelectorAll("[data-portal-bit]:checked"))
      .map((input) => Number.parseInt(input.dataset.portalBit, 10));
  }
  return changes;
}

function setAllEditorPortals(active) {
  document.querySelectorAll("[data-portal-bit]").forEach((input) => {
    input.checked = active;
  });
}

async function teleportToSelectedMarker() {
  const marker = state.selectedMarker;
  if (!marker || !state.activeSave) return;
  let destination = marker;
  let destinationNote = marker.label || marker.id;
  if (marker.id.endsWith("-inside")) {
    const outsideId = marker.id.slice(0, -7);
    const outside = state.markersData?.caves?.markers?.find((item) => item.id === outsideId);
    if (outside) {
      destination = outside;
      destinationNote = `${marker.label || marker.id} (entrada exterior)`;
    }
  }
  state.teleportTarget = {
    x: Math.round(Math.max(0, Math.min(MAP_WIDTH, destination.x))),
    y: Math.round(Math.max(0, Math.min(MAP_HEIGHT, destination.y))),
    marker_id: marker.id,
    label: destinationNote
  };
  hidePopup();
  await openEditor();
  updateTeleportSummary();
}

function appendCombatArtRow(art) {
  const arts = document.getElementById("editor-combat-arts");
  if (arts.querySelector(`[data-art-id="${art.id}"]`)) return;
  const row = document.createElement("div");
  row.className = "editor-row";
  row.dataset.artRow = art.id;
  const name = document.createElement("span");
  name.textContent = `${art.name} (ID ${art.id})`;
  const input = document.createElement("input");
  input.type = "number";
  input.min = "1";
  input.max = "255";
  input.value = art.level || 1;
  input.dataset.artId = art.id;
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "remove-art";
  remove.textContent = "Remover";
  remove.addEventListener("click", () => row.remove());
  row.appendChild(name);
  row.appendChild(input);
  row.appendChild(remove);
  arts.appendChild(row);
}

function addSelectedCombatArt() {
  if (!state.editorData) return;
  const select = document.getElementById("editor-add-art-select");
  const artId = Number.parseInt(select.value, 10);
  const option = state.editorData.combat_art_options.find((art) => art.id === artId);
  if (option) appendCombatArtRow({ ...option, level: 1 });
}

async function exportEditedSave() {
  if (!state.editorData || !state.activeSave) return;
  const button = document.getElementById("btn-export-save");
  button.disabled = true;
  setEditorStatus("Gerando uma copia editada...");
  try {
    const res = await fetch("/api/editor/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file: state.activeSave,
        changes: collectEditorChanges(),
        teleport: state.teleportTarget
      })
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `Status ${res.status}`);
    const link = document.getElementById("editor-download");
    link.href = data.download_url;
    link.download = data.file;
    link.textContent = `Baixar ${data.file}`;
    link.classList.remove("hidden");
    setEditorStatus(`Exportacao criada em data/exports/${data.file}`);
  } catch (err) {
    setEditorStatus(`Erro: ${err.message}`, true);
  } finally {
    button.disabled = false;
  }
}

async function saveEditedSaveDirect() {
  if (!state.editorData || !state.activeSave || !state.editorData.can_save_direct) return;
  const button = document.getElementById("btn-save-direct");
  button.disabled = true;
  setEditorStatus("Validando, criando backup e salvando na pasta do jogo...");
  try {
    const res = await fetch("/api/editor/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file: state.activeSave,
        changes: collectEditorChanges(),
        teleport: state.teleportTarget
      })
    });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `Status ${res.status}`);
    state.editorData = data.editor;
    state.teleportTarget = null;
    populateEditor(data.editor);
    await loadSaveData(state.activeSave);
    setEditorStatus(`Save atualizado. Backup criado: ${data.backup}`);
  } catch (err) {
    setEditorStatus(`Erro: ${err.message}`, true);
  } finally {
    button.disabled = !state.editorData?.can_save_direct;
  }
}

function updateTeleportSummary() {
  const summary = document.getElementById("teleport-summary");
  if (!state.teleportTarget) {
    summary.textContent = "Nenhum destino selecionado.";
  } else {
    const label = state.teleportTarget.label ? `${state.teleportTarget.label} — ` : "";
    summary.textContent = `Destino: ${label}X=${state.teleportTarget.x}, Y=${state.teleportTarget.y}`;
    document.getElementById("editor-panel").classList.remove("hidden");
  }
}

function setEditorStatus(message, isError = false) {
  const status = document.getElementById("editor-status");
  status.textContent = message;
  status.style.color = isError ? "#f87171" : "";
}

async function uploadSaveFile(file) {
  try {
    const formData = new FormData();
    formData.append("file", file, file.name);

    const res = await fetch("/api/save/upload", {
      method: "POST",
      body: formData
    });

    if (!res.ok) {
      throw new Error(`Status ${res.status}`);
    }

    const data = await res.json();
    if (data.error) {
      console.error("Erro no envio:", data.error);
      return;
    }

    const select = document.getElementById("select-save");
    let existingOpt = null;
    for (const opt of select.options) {
      if (opt.value === data.file) {
        existingOpt = opt;
        break;
      }
    }

    const labelText = `${data.file} - ${data.hero_name} (Nv ${data.level} ${data.character_class}) [${data.explored_ratio}%]`;
    if (existingOpt) {
      existingOpt.textContent = labelText;
      existingOpt.selected = true;
    } else {
      const opt = document.createElement("option");
      opt.value = data.file;
      opt.textContent = labelText;
      select.insertBefore(opt, select.firstChild);
      opt.selected = true;
    }

    state.activeSave = data.file;
    state.activeSaveData = data;
    updateHeroBadge(data);
    loadFogImage(data.file);
    recomputeQuestStatuses();
    updateMarkerCounts();
  } catch (err) {
    console.error("Erro ao enviar arquivo de save:", err);
  }
}

function handleSearch(term) {
  const box = document.getElementById("search-results-box");
  const list = document.getElementById("search-results-list");
  list.innerHTML = "";

  if (!term || term.length < 2 || !state.markersData) {
    box.style.display = "none";
    return;
  }

  const matches = [];
  const lower = term.toLowerCase();

  for (const [category, group] of Object.entries(state.markersData)) {
    if (!group || !group.markers) continue;
    for (const m of group.markers) {
      const label = (m.label || "").toLowerCase();
      const desc = (m.description || "").toLowerCase();
      if (label.includes(lower) || desc.includes(lower)) {
        matches.push({ category, marker: m });
        if (matches.length >= 25) break;
      }
    }
    if (matches.length >= 25) break;
  }

  if (matches.length === 0) {
    box.style.display = "none";
    return;
  }

  for (const { category, marker } of matches) {
    const li = document.createElement("li");
    li.textContent = `${marker.label || marker.id} (${category})`;
    li.addEventListener("click", () => {
      state.viewX = marker.x;
      state.viewY = marker.y;
      state.zoomIdx = Math.max(state.zoomIdx, 4);
      showPopup(marker, window.innerWidth / 2, window.innerHeight / 2);
    });
    list.appendChild(li);
  }
  box.style.display = "block";
}

async function loadSaves() {
  try {
    const res = await fetch("/api/saves");
    const saves = await res.json();
    const select = document.getElementById("select-save");
    select.innerHTML = "";

    if (saves.length === 0) {
      const opt = document.createElement("option");
      opt.textContent = "Nenhum save encontrado";
      select.appendChild(opt);
      return;
    }

    for (const s of saves) {
      const opt = document.createElement("option");
      opt.value = s.file;
      opt.textContent = `${s.file} - ${s.hero_name} (Nv ${s.level} ${s.character_class}) [${s.explored_ratio}%]`;
      select.appendChild(opt);
    }

    state.activeSave = saves[0].file;
    loadSaveData(state.activeSave);
  } catch (err) {
    console.error("Erro ao carregar saves:", err);
  }
}

async function loadSaveData(fileName) {
  try {
    const res = await fetch(`/api/save?file=${encodeURIComponent(fileName)}`);
    const data = await res.json();
    state.activeSaveData = data;
    updateHeroBadge(data);
    loadFogImage(fileName);
    recomputeQuestStatuses();
    updateMarkerCounts();
  } catch (err) {
    console.error("Erro ao obter detalhes do save:", err);
  }
}

function updateHeroBadge(data) {
  if (state.liveMode) return;
  document.getElementById("badge-name").textContent = data.hero_name || "Heroi";
  document.getElementById("badge-details").textContent = `Nv ${data.level} ${data.character_class}`;
  document.getElementById("badge-explored").textContent = `${data.explored_ratio}% explorado`;
}

function loadFogImage(fileName) {
  const img = new Image();
  img.decoding = "async";
  img.src = `/api/fog?file=${encodeURIComponent(fileName)}&w=${MAP_WIDTH / 16}&h=${MAP_HEIGHT / 16}&t=${Date.now()}`;
  img.onload = () => {
    state.fogImage = img;
  };
}

async function loadMarkers() {
  try {
    const res = await fetch("/api/markers");
    const data = await res.json();
    state.markersData = data;
    recomputeQuestStatuses();
    updateMarkerCounts();
  } catch (err) {
    console.error("Erro ao carregar catalogo de marcadores:", err);
  }
}

async function loadRegions() {
  try {
    const res = await fetch("/api/regions");
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `Status ${res.status}`);
    state.regionsData = data.regions || [];
  } catch (err) {
    console.error("Erro ao carregar regioes:", err);
  }
}

function recomputeQuestStatuses() {
  state.completedMarkerIds.clear();
  state.activeMarkerIds.clear();
  state.questStatusById.clear();

  if (state.liveMode || !state.activeSaveData) {
    return;
  }

  const questStates = state.activeSaveData.quest_states || {};
  for (const [mid, st] of Object.entries(questStates)) {
    state.questStatusById.set(mid, st);
    if (st === "completed") {
      state.completedMarkerIds.add(mid);
    } else if (st === "active") {
      state.activeMarkerIds.add(mid);
    }
  }
}

function updateMarkerCounts() {
  if (!state.markersData) return;
  const getCount = (key) => (state.markersData[key] && state.markersData[key].markers) ? state.markersData[key].markers.length : 0;
  document.getElementById("count-dragons").textContent = getCount("dragons");
  document.getElementById("count-bosses").textContent = getCount("regionBoss");
  document.getElementById("count-bounties").textContent = getCount("bountyHunt");
  document.getElementById("count-caves").textContent = getCount("caves");
  document.getElementById("count-chests").textContent = getCount("chests");
  document.getElementById("count-portals").textContent = state.liveMode
    ? "-"
    : (state.activeSaveData?.unlocked_portal_bits?.length
      ?? state.activeSaveData?.unlocked_portals?.length
      ?? 0);
  updateQuestCounts();
}

function getQuestStatus(questMarker) {
  return state.questStatusById.get(questMarker.id) || "unknown";
}

function toggleLiveMode() {
  state.liveMode = !state.liveMode;
  state.liveHasCentered = false;
  const button = document.getElementById("btn-live-mode");
  const banner = document.getElementById("live-status");
  button.classList.toggle("active", state.liveMode);
  button.textContent = state.liveMode ? "Voltar ao save" : "Ao vivo";
  banner.classList.toggle("hidden", !state.liveMode);
  recomputeQuestStatuses();
  updateMarkerCounts();
  if (state.liveMode) {
    pollLiveStatus();
  } else if (state.activeSaveData) {
    state.liveData = null;
    updateHeroBadge(state.activeSaveData);
  }
}

async function pollLiveStatus() {
  if (!state.liveMode || state.livePolling) return;
  state.livePolling = true;
  try {
    const res = await fetch(`/api/live?t=${Date.now()}`, { cache: "no-store" });
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.error || `Status ${res.status}`);
    state.liveData = data;
    updateLiveStatus(data);
    if (data.status === "connected" && data.player_pos && !state.liveHasCentered) {
      state.viewX = data.player_pos.x;
      state.viewY = data.player_pos.y;
      state.zoomIdx = Math.max(state.zoomIdx, 4);
      state.liveHasCentered = true;
    }
  } catch (err) {
    const data = {
      status: "server_error",
      message: `Nao foi possivel consultar o modo ao vivo: ${err.message}`
    };
    state.liveData = data;
    updateLiveStatus(data);
  } finally {
    state.livePolling = false;
  }
}

function updateLiveStatus(data) {
  if (!state.liveMode) return;
  const banner = document.getElementById("live-status");
  banner.dataset.status = data.status;
  document.getElementById("live-status-title").textContent = data.status === "connected"
    ? "Modo ao vivo conectado"
    : "Modo ao vivo";
  document.getElementById("live-status-message").textContent = data.message || "Aguardando telemetria...";
  document.getElementById("badge-name").textContent = "Ao vivo";
  document.getElementById("badge-details").textContent = data.status === "connected"
    ? `PID ${data.pid}`
    : "Sem telemetria";
  document.getElementById("badge-explored").textContent = data.player_pos
    ? `X ${Math.round(data.player_pos.x)} | Y ${Math.round(data.player_pos.y)}`
    : "Aguardando jogo/mod";
}

function updateQuestCounts() {
  if (!state.markersData || !state.markersData.quests) return;
  const quests = state.markersData.quests.markers || [];

  const completed = state.completedMarkerIds.size;
  const active = state.activeMarkerIds.size;
  const available = quests.filter((quest) => getQuestStatus(quest) === "available").length;

  document.getElementById("count-quests-completed").textContent = completed;
  document.getElementById("count-quests-active").textContent = active;
  document.getElementById("count-quests-available").textContent = available;
}

function getTileImage(level, tx, ty, priority = "auto") {
  const key = `${level}/${tx}_${ty}`;
  if (state.tileCache.has(key)) {
    return state.tileCache.get(key);
  }

  const padX = String(tx).padStart(3, "0");
  const padY = String(ty).padStart(3, "0");
  const img = new Image();
  img.decoding = "async";
  img.fetchPriority = priority;
  img.src = `/tiles/${level}/${padX}_${padY}.webp`;
  img.onload = () => {
    state.tileCache.set(key, img);
  };
  img.onerror = () => {
    state.tileCache.set(key, null);
  };
  state.tileCache.set(key, img);
  return img;
}

function getVisibleTileBounds(zoom, margin = 0) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.width / dpr;
  const h = canvas.height / dpr;
  const topLeft = screenToWorld(0, 0);
  const bottomRight = screenToWorld(w, h);
  const worldTileSize = TILE_SIZE * zoom.scale;
  const lastTileX = Math.ceil(MAP_WIDTH / worldTileSize) - 1;
  const lastTileY = Math.ceil(MAP_HEIGHT / worldTileSize) - 1;

  return {
    minX: Math.max(0, Math.floor(topLeft.x / worldTileSize) - margin),
    maxX: Math.min(lastTileX, Math.floor(bottomRight.x / worldTileSize) + margin),
    minY: Math.max(0, Math.floor(topLeft.y / worldTileSize) - margin),
    maxY: Math.min(lastTileY, Math.floor(bottomRight.y / worldTileSize) + margin)
  };
}

function drawTileLevel(tileZoom, requestMissing = false) {
  const currentZoom = getZoom();
  const bounds = getVisibleTileBounds(tileZoom);
  const screenTileSize = TILE_SIZE * tileZoom.scale / currentZoom.scale;

  for (let tx = bounds.minX; tx <= bounds.maxX; tx++) {
    for (let ty = bounds.minY; ty <= bounds.maxY; ty++) {
      const key = `${tileZoom.level}/${tx}_${ty}`;
      const img = requestMissing
        ? getTileImage(tileZoom.level, tx, ty, "high")
        : state.tileCache.get(key);
      if (!img || !img.complete || img.naturalWidth === 0) continue;

      const tileWorldX = tx * TILE_SIZE * tileZoom.scale;
      const tileWorldY = ty * TILE_SIZE * tileZoom.scale;
      const spos = worldToScreen(tileWorldX, tileWorldY);
      ctx.drawImage(img, spos.x, spos.y, screenTileSize, screenTileSize);
    }
  }
}

function prefetchTileLevel(tileZoom) {
  // Um anel extra evita o branco ao arrastar ou trocar o nivel de zoom.
  const bounds = getVisibleTileBounds(tileZoom, 1);
  for (let tx = bounds.minX; tx <= bounds.maxX; tx++) {
    for (let ty = bounds.minY; ty <= bounds.maxY; ty++) {
      getTileImage(tileZoom.level, tx, ty, "low");
    }
  }
}

function scheduleAdjacentTilePrefetch() {
  const zoom = getZoom();
  const viewportKey = [
    state.zoomIdx,
    Math.round(state.viewX / (TILE_SIZE * zoom.scale)),
    Math.round(state.viewY / (TILE_SIZE * zoom.scale)),
    canvas.width,
    canvas.height
  ].join(":");
  if (viewportKey === state.lastViewportKey) return;

  state.lastViewportKey = viewportKey;
  window.clearTimeout(state.prefetchTimer);
  state.prefetchTimer = window.setTimeout(() => {
    const previous = ZOOM_LEVELS[state.zoomIdx - 1];
    const next = ZOOM_LEVELS[state.zoomIdx + 1];
    if (previous) prefetchTileLevel(previous);
    if (next) prefetchTileLevel(next);
  }, 100);
}

function renderLoop() {
  render();
  requestAnimationFrame(renderLoop);
}

function render() {
  const dpr = window.devicePixelRatio || 1;
  ctx.save();
  ctx.scale(dpr, dpr);

  const w = canvas.width / dpr;
  const h = canvas.height / dpr;

  ctx.fillStyle = "#07090d";
  ctx.fillRect(0, 0, w, h);

  const zoom = getZoom();
  const scale = 1 / zoom.scale;

  // Durante a troca de zoom, usa tiles ja decodificados como base visual.
  for (const tileZoom of ZOOM_LEVELS) {
    if (tileZoom !== zoom) drawTileLevel(tileZoom);
  }
  drawTileLevel(zoom, true);
  scheduleAdjacentTilePrefetch();

  if (!state.liveMode && document.getElementById("chk-fog").checked && state.fogImage && state.fogImage.complete) {
    const mapTopLeft = worldToScreen(0, 0);
    const mapScreenW = MAP_WIDTH * scale;
    const mapScreenH = MAP_HEIGHT * scale;
    ctx.drawImage(state.fogImage, mapTopLeft.x, mapTopLeft.y, mapScreenW, mapScreenH);
  }

  renderRegions();
  renderMarkers();
  renderPlayer();
  renderTeleportTarget();

  ctx.restore();
}

function colorWithAlpha(hex, alpha) {
  const normalized = hex.replace("#", "");
  const value = Number.parseInt(normalized, 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

function renderRegions() {
  if (!state.regionsData) return;
  const showBoundaries = document.getElementById("chk-regions").checked;
  const showLabels = document.getElementById("chk-region-labels").checked;
  if (!showBoundaries && !showLabels) return;

  if (showBoundaries) {
    ctx.save();
    ctx.lineWidth = 1.5;
    for (const region of state.regionsData) {
      ctx.fillStyle = colorWithAlpha(region.color, 0.22);
      ctx.strokeStyle = region.color;
      for (const boundary of region.boundaries || []) {
        if (!boundary.length) continue;
        const first = worldToScreen(boundary[0].x, boundary[0].y);
        ctx.beginPath();
        ctx.moveTo(first.x, first.y);
        for (let index = 1; index < boundary.length; index++) {
          const point = worldToScreen(boundary[index].x, boundary[index].y);
          ctx.lineTo(point.x, point.y);
        }
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  if (showLabels) {
    const fontSizes = [17, 20, 22, 24, 26, 28, 32, 40];
    const fontSize = fontSizes[state.zoomIdx] || 20;
    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `${fontSize}px "Carolingia", serif`;
    ctx.fillStyle = "#ffffff";
    ctx.strokeStyle = "rgba(0, 0, 0, 0.9)";
    ctx.lineWidth = fontSize > 24 ? 4 : 3;
    ctx.lineJoin = "round";
    for (const region of state.regionsData) {
      for (const label of region.labels || []) {
        const screen = worldToScreen(label.x, label.y);
        const lines = String(label.text).split("\n");
        const lineHeight = fontSize - 2;
        ctx.save();
        ctx.translate(screen.x, screen.y);
        if (label.angle) ctx.rotate(label.angle * Math.PI / 180);
        lines.forEach((line, index) => {
          const y = (index - (lines.length - 1) / 2) * lineHeight;
          ctx.strokeText(line, 0, y);
          ctx.fillText(line, 0, y);
        });
        ctx.restore();
      }
    }
    ctx.restore();
  }
}

function renderMarkers() {
  if (!state.markersData) return;

  const showCompleted = document.getElementById("chk-quests-completed").checked;
  const showActive = document.getElementById("chk-quests-active").checked;
  const showAvailable = document.getElementById("chk-quests-available").checked;
  const showPortals = document.getElementById("chk-portals").checked;
  const showDragons = document.getElementById("chk-dragons").checked;
  const showBosses = document.getElementById("chk-bosses").checked;
  const showBounties = document.getElementById("chk-bounties").checked;
  const showCaves = document.getElementById("chk-caves").checked;
  const showChests = document.getElementById("chk-chests").checked;

  if (state.markersData.quests && (showCompleted || showActive || showAvailable)) {
    for (const m of state.markersData.quests.markers) {
      const st = getQuestStatus(m);
      if (st === "completed" && !showCompleted) continue;
      if (st === "active" && !showActive) continue;
      if ((st === "available" || st === "unavailable" || st === "unknown") && !showAvailable) continue;

      let color = "#eab308";
      if (st === "completed") color = "#38bdf8";
      else if (st === "active") color = "#22c55e";
      else if (st === "unavailable" || st === "unknown") color = "#64748b";

      drawMarkerDot(m.x, m.y, color, 5, m === state.hoveredMarker);
    }
  }

  if (showPortals && state.markersData.portals) {
    for (const m of state.markersData.portals.markers) {
      const portalNumber = Number.parseInt(m.id.slice("portal-".length), 10);
      const portalBits = state.liveMode ? null : state.activeSaveData?.unlocked_portal_bits;
      const unlocked = !state.liveMode && (Array.isArray(portalBits)
        ? portalBits.includes(Number(m.portalBit))
        : state.activeSaveData?.unlocked_portals?.includes(portalNumber));
      drawMarkerDiamond(m.x, m.y, unlocked ? "#818cf8" : "#475569", 6, m === state.hoveredMarker);
    }
  }

  if (showDragons && state.markersData.dragons) {
    for (const m of state.markersData.dragons.markers) {
      drawMarkerPolygon(m.x, m.y, "#ef4444", 7, 5, m === state.hoveredMarker);
    }
  }

  if (showBosses && state.markersData.regionBoss) {
    for (const m of state.markersData.regionBoss.markers) {
      drawMarkerDot(m.x, m.y, "#f97316", 6, m === state.hoveredMarker);
    }
  }

  if (showBounties && state.markersData.bountyHunt) {
    for (const m of state.markersData.bountyHunt.markers) {
      drawMarkerDot(m.x, m.y, "#ec4899", 5, m === state.hoveredMarker);
    }
  }

  if (showCaves && state.markersData.caves) {
    for (const m of state.markersData.caves.markers) {
      drawMarkerPolygon(m.x, m.y, "#94a3b8", 4, 3, m === state.hoveredMarker);
    }
  }

  if (showChests && state.markersData.chests) {
    for (const m of state.markersData.chests.markers) {
      drawMarkerSquare(m.x, m.y, "#d97706", 5, m === state.hoveredMarker);
    }
  }
}

function drawMarkerDot(wx, wy, color, radius, isHovered) {
  const spos = worldToScreen(wx, wy);
  ctx.beginPath();
  ctx.arc(spos.x, spos.y, isHovered ? radius + 3 : radius, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = "#0b0d12";
  ctx.stroke();
}

function drawMarkerDiamond(wx, wy, color, size, isHovered) {
  const spos = worldToScreen(wx, wy);
  const s = isHovered ? size + 3 : size;
  ctx.beginPath();
  ctx.moveTo(spos.x, spos.y - s);
  ctx.lineTo(spos.x + s, spos.y);
  ctx.lineTo(spos.x, spos.y + s);
  ctx.lineTo(spos.x - s, spos.y);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = "#0b0d12";
  ctx.stroke();
}

function drawMarkerSquare(wx, wy, color, size, isHovered) {
  const spos = worldToScreen(wx, wy);
  const s = isHovered ? size + 3 : size;
  ctx.beginPath();
  ctx.rect(spos.x - s, spos.y - s, s * 2, s * 2);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = "#0b0d12";
  ctx.stroke();
}

function drawMarkerPolygon(wx, wy, color, radius, sides, isHovered) {
  const spos = worldToScreen(wx, wy);
  const r = isHovered ? radius + 3 : radius;
  ctx.beginPath();
  for (let i = 0; i < sides; i++) {
    const a = (i * 2 * Math.PI) / sides - Math.PI / 2;
    const x = spos.x + r * Math.cos(a);
    const y = spos.y + r * Math.sin(a);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = "#0b0d12";
  ctx.stroke();
}

function renderPlayer() {
  if (!document.getElementById("chk-player").checked) return;
  const source = state.liveMode ? state.liveData : state.activeSaveData;
  if (!source || !source.player_pos) return;

  const pos = source.player_pos;
  const spos = worldToScreen(pos.x, pos.y);

  const t = (Date.now() % 2000) / 2000;
  const pulseRadius = 8 + t * 14;
  const alpha = 1.0 - t;

  ctx.beginPath();
  ctx.arc(spos.x, spos.y, pulseRadius, 0, Math.PI * 2);
  ctx.strokeStyle = `rgba(59, 130, 246, ${alpha})`;
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(spos.x, spos.y, 6, 0, Math.PI * 2);
  ctx.fillStyle = "#3b82f6";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = "#ffffff";
  ctx.stroke();
}

function renderTeleportTarget() {
  if (!state.teleportTarget) return;
  const pos = worldToScreen(state.teleportTarget.x, state.teleportTarget.y);
  ctx.save();
  ctx.strokeStyle = "#f97316";
  ctx.fillStyle = "rgba(249, 115, 22, 0.2)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(pos.x, pos.y, 11, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(pos.x - 16, pos.y);
  ctx.lineTo(pos.x + 16, pos.y);
  ctx.moveTo(pos.x, pos.y - 16);
  ctx.lineTo(pos.x, pos.y + 16);
  ctx.stroke();
  ctx.restore();
}

function getMarkerAt(sx, sy) {
  if (!state.markersData) return null;
  const threshold = 12;

  for (const group of Object.values(state.markersData)) {
    if (!group || !group.markers) continue;
    for (const m of group.markers) {
      const spos = worldToScreen(m.x, m.y);
      const dist = Math.hypot(spos.x - sx, spos.y - sy);
      if (dist <= threshold) {
        return m;
      }
    }
  }
  return null;
}

function checkMarkerHover(sx, sy) {
  const m = getMarkerAt(sx, sy);
  if (m !== state.hoveredMarker) {
    state.hoveredMarker = m;
    viewport.style.cursor = m ? "pointer" : (state.isDragging ? "grabbing" : "grab");
  }
}

function showPopup(marker, clientX, clientY) {
  state.selectedMarker = marker;

  const catEl = document.getElementById("popup-category");
  const titleEl = document.getElementById("popup-title");
  const statusEl = document.getElementById("popup-status");
  const descEl = document.getElementById("popup-desc");
  const coordsEl = document.getElementById("popup-coords");

  titleEl.textContent = marker.label || marker.id;
  let internalId = "";
  if (marker.questId !== undefined) {
    internalId = ` | ID interno: ${marker.questId}`;
  } else if (marker.questIds) {
    internalId = ` | IDs por classe: ${marker.questIds.join("/")}`;
  }
  coordsEl.textContent = `Coordenadas: X=${marker.x}, Y=${marker.y}${internalId}`;
  descEl.textContent = marker.description || "Nenhuma descricao disponivel.";

  if (marker.id.startsWith("quest-")) {
    catEl.textContent = "Missao Secundaria";
    const st = getQuestStatus(marker);
    if (state.liveMode) {
      statusEl.textContent = "Estado ainda nao disponivel no modo ao vivo";
      statusEl.className = "popup-status status-unknown";
    } else if (st === "completed") {
      statusEl.textContent = "Concluida";
      statusEl.className = "popup-status status-completed";
    } else if (st === "active") {
      statusEl.textContent = "Em Andamento";
      statusEl.className = "popup-status status-active";
    } else if (st === "available") {
      statusEl.textContent = "Nao Iniciada / Disponivel";
      statusEl.className = "popup-status status-available";
    } else if (st === "unavailable") {
      statusEl.textContent = "ID vinculado, mas indisponivel nesta campanha";
      statusEl.className = "popup-status status-unknown";
    } else {
      statusEl.textContent = "Marcador ainda nao associado ao ID interno da missao";
      statusEl.className = "popup-status status-unknown";
    }
    statusEl.style.display = "inline-block";
  } else if (marker.id.startsWith("portal-")) {
    catEl.textContent = "Portal de Teletransporte";
    const portalNumber = Number.parseInt(marker.id.slice("portal-".length), 10);
    const portalBits = state.activeSaveData?.unlocked_portal_bits;
    const unlocked = !state.liveMode && (Array.isArray(portalBits)
      ? portalBits.includes(Number(marker.portalBit))
      : state.activeSaveData?.unlocked_portals?.includes(portalNumber));
    statusEl.textContent = state.liveMode
      ? "Estado ainda nao disponivel no modo ao vivo"
      : (unlocked ? "Ativado" : "Nao ativado");
    statusEl.className = `popup-status ${unlocked ? "status-active" : "status-unknown"}`;
    statusEl.style.display = "inline-block";
  } else if (marker.id.startsWith("dragon-")) {
    catEl.textContent = "Dragao de Ancaria";
    statusEl.style.display = "none";
  } else if (marker.id.startsWith("cave-")) {
    catEl.textContent = "Entrada de Caverna";
    statusEl.style.display = "none";
  } else if (marker.id.startsWith("stash-")) {
    catEl.textContent = "Bau Pessoal / Stash";
    statusEl.style.display = "none";
  } else if (marker.id.startsWith("target-")) {
    catEl.textContent = "Alvo de Recompensa";
    statusEl.style.display = "none";
  } else if (marker.id.startsWith("region-")) {
    catEl.textContent = "Chefe de Regiao";
    statusEl.style.display = "none";
  } else {
    catEl.textContent = "Ponto de Interesse";
    statusEl.style.display = "none";
  }

  const rect = viewport.getBoundingClientRect();
  let left = clientX - rect.left + 15;
  let top = clientY - rect.top + 15;

  if (left + 270 > rect.width) left = clientX - rect.left - 275;
  if (top + 225 > rect.height) top = clientY - rect.top - 225;

  popup.style.left = `${Math.max(10, left)}px`;
  popup.style.top = `${Math.max(10, top)}px`;
  popup.style.display = "block";
}

function hidePopup() {
  popup.style.display = "none";
  state.selectedMarker = null;
}

window.addEventListener("DOMContentLoaded", init);
