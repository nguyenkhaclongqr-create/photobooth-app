(() => {
  const state = {
    sessions: [],
    frames: [],
    selectedSessionId: null,
    selectedFrameId: null,
    selectedPhotos: [], // array of photo filenames in slot order
    filter: "none",
    swapSlotIndex: null,
    exporting: false,
  };

  const imageCache = new Map(); // url -> HTMLImageElement

  // DOM Elements
  const studioTitle = document.getElementById("studioTitle");
  const liveStatus = document.getElementById("liveStatus");
  const sessionsStrip = document.getElementById("sessionsStrip");
  const sessionCountPill = document.getElementById("sessionCountPill");
  const photoGrid = document.getElementById("photoGrid");
  const pickPhotosHeading = document.getElementById("pickPhotosHeading");
  const selectedCountPill = document.getElementById("selectedCountPill");
  const frameGrid = document.getElementById("frameGrid");
  const frameCountPill = document.getElementById("frameCountPill");
  const filterRow = document.getElementById("filterRow");
  const previewCanvas = document.getElementById("previewCanvas");
  const previewHint = document.getElementById("previewHint");
  const btnExport = document.getElementById("btnExport");
  const btnRefresh = document.getElementById("btnRefresh");
  const btnUploadPhotos = document.getElementById("btnUploadPhotos");
  const uploadPhotosInput = document.getElementById("uploadPhotosInput");
  const btnAutoPick = document.getElementById("btnAutoPick");
  const btnClearPick = document.getElementById("btnClearPick");

  // Modal Elements
  const exportModal = document.getElementById("exportModal");
  const btnCloseModal = document.getElementById("btnCloseModal");
  const exportResultImg = document.getElementById("exportResultImg");
  const exportQrImg = document.getElementById("exportQrImg");
  const exportQrUrl = document.getElementById("exportQrUrl");
  const btnDirectDownload = document.getElementById("btnDirectDownload");
  const btnPrintPhoto = document.getElementById("btnPrintPhoto");
  const btnNewTurn = document.getElementById("btnNewTurn");
  const toastEl = document.getElementById("toast");

  const ctx = previewCanvas.getContext("2d");

  let toastTimer = null;
  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2600);
  }

  function loadImage(url) {
    if (imageCache.has(url)) {
      const cached = imageCache.get(url);
      if (cached.complete && cached.naturalWidth > 0) {
        return Promise.resolve(cached);
      }
    }
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = () => {
        imageCache.set(url, img);
        resolve(img);
      };
      img.onerror = reject;
      img.src = url;
    });
  }

  function getSelectedSession() {
    return state.sessions.find((s) => s.id === state.selectedSessionId) || null;
  }

  function getSelectedFrame() {
    return state.frames.find((f) => f.id === state.selectedFrameId) || null;
  }

  function getRequiredSlotCount() {
    const frame = getSelectedFrame();
    return frame && frame.slots && frame.slots.length > 0 ? frame.slots.length : 4;
  }

  // ---------- Data Loading ----------

  async function fetchInfo() {
    try {
      const res = await fetch("/api/info");
      const data = await res.json();
      if (data.settings && data.settings.studio_name) {
        studioTitle.textContent = data.settings.studio_name;
      }
    } catch (e) {
      console.error(e);
    }
  }

  async function fetchFrames() {
    try {
      const res = await fetch("/api/frames");
      const data = await res.json();
      state.frames = data.frames || [];
      if (!state.frames.some((f) => f.id === state.selectedFrameId)) {
        state.selectedFrameId = state.frames.length ? state.frames[0].id : null;
      }
      // Trim selected photos if new frame has fewer slots
      const maxSlots = getRequiredSlotCount();
      if (state.selectedPhotos.length > maxSlots) {
        state.selectedPhotos = state.selectedPhotos.slice(0, maxSlots);
      }
      renderFrames();
      renderPhotos();
      await renderPreview();
    } catch (e) {
      console.error("Failed to fetch frames", e);
    }
  }

  async function fetchSessions(autoSelectNewest = false) {
    try {
      const prevNewest = state.sessions.length ? state.sessions[0].id : null;
      const res = await fetch("/api/sessions");
      const data = await res.json();
      state.sessions = data.sessions || [];

      const newestId = state.sessions.length ? state.sessions[0].id : null;
      const currentExists = state.sessions.some((s) => s.id === state.selectedSessionId);

      if (!currentExists) {
        state.selectedSessionId = newestId;
        state.selectedPhotos = [];
      } else if (autoSelectNewest && newestId && newestId !== prevNewest) {
        state.selectedSessionId = newestId;
        state.selectedPhotos = [];
        showToast("📸 Phát hiện lượt chụp mới! Đã tự động chuyển sang lượt mới nhất.");
      }

      // Filter out any selected photos that no longer exist
      const session = getSelectedSession();
      if (session) {
        const validSet = new Set(session.photos.map((p) => p.filename));
        state.selectedPhotos = state.selectedPhotos.filter((fn) => validSet.has(fn));
      } else {
        state.selectedPhotos = [];
      }

      renderSessions();
      renderPhotos();
      await renderPreview();
    } catch (e) {
      console.error("Failed to fetch sessions", e);
    }
  }

  // ---------- Rendering UI ----------

  function renderSessions() {
    sessionCountPill.textContent = `${state.sessions.length} lượt chụp`;
    if (!state.sessions.length) {
      sessionsStrip.innerHTML = `
        <div class="empty-state" style="width:100%">
          <strong>Chưa có lượt chụp nào trong thư mục hot_folder</strong>
          Hãy chụp ảnh từ máy ảnh hoặc vào <a href="/admin" style="color:var(--accent)">Trang Quản Trị</a> bấm "Chụp giả lập / Tạo ảnh test".
        </div>`;
      return;
    }

    sessionsStrip.innerHTML = state.sessions
      .map((s, idx) => {
        const thumbs = s.photos.slice(0, 3);
        const isActive = s.id === state.selectedSessionId;
        return `
          <div class="session-card ${isActive ? "active" : ""}" data-session-id="${escapeHtml(s.id)}">
            ${idx === 0 ? '<span class="badge-new">MỚI NHẤT</span>' : ""}
            <div class="session-thumbs">
              ${thumbs.map((p) => `<img src="${p.thumb_url}" alt="" loading="lazy" />`).join("")}
            </div>
            <div class="session-name" title="${escapeHtml(s.name)}">${escapeHtml(s.name)}</div>
            <div class="session-meta">
              <span>🖼️ ${s.photo_count} ảnh</span>
              <span>${escapeHtml(s.updated_label.split(" • ")[0])}</span>
            </div>
          </div>
        `;
      })
      .join("");

    sessionsStrip.querySelectorAll(".session-card").forEach((el) => {
      el.addEventListener("click", () => {
        const sid = el.getAttribute("data-session-id");
        if (sid !== state.selectedSessionId) {
          state.selectedSessionId = sid;
          state.selectedPhotos = [];
          state.swapSlotIndex = null;
          renderSessions();
          renderPhotos();
          renderPreview();
        }
      });
    });
  }

  function renderPhotos() {
    const needed = getRequiredSlotCount();
    const count = state.selectedPhotos.length;
    pickPhotosHeading.textContent = `Chọn ${needed} tấm ảnh ưng nhất`;
    selectedCountPill.textContent = `Đã chọn ${count} / ${needed}`;
    selectedCountPill.classList.toggle("ready", count === needed);

    const session = getSelectedSession();
    if (!session || !session.photos.length) {
      photoGrid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <strong>Chưa có ảnh trong lượt chụp này</strong>
          Vào <a href="/admin" style="color:var(--accent)">Trang Quản Trị</a> để tạo bộ ảnh test ngay!
        </div>`;
      updateExportButton();
      return;
    }

    photoGrid.innerHTML = session.photos
      .map((p) => {
        const orderIdx = state.selectedPhotos.indexOf(p.filename);
        const isSelected = orderIdx !== -1;
        return `
          <div class="photo-tile ${isSelected ? "selected" : ""}" data-filename="${escapeHtml(p.filename)}">
            <img src="${p.thumb_url}" alt="${escapeHtml(p.filename)}" loading="lazy" />
            ${isSelected ? `<div class="photo-order">${orderIdx + 1}</div>` : ""}
            <div class="photo-label">${escapeHtml(p.filename)}</div>
          </div>
        `;
      })
      .join("");

    photoGrid.querySelectorAll(".photo-tile").forEach((tile) => {
      tile.addEventListener("click", () => {
        const fn = tile.getAttribute("data-filename");
        togglePhotoSelection(fn);
      });
    });

    updateExportButton();
  }

  function togglePhotoSelection(filename) {
    const needed = getRequiredSlotCount();
    const idx = state.selectedPhotos.indexOf(filename);
    if (idx !== -1) {
      state.selectedPhotos.splice(idx, 1);
    } else {
      if (state.selectedPhotos.length >= needed) {
        showToast(`Bạn đã chọn đủ ${needed} ảnh! Bấm vào ảnh đang chọn để bỏ bớt trước.`);
        return;
      }
      state.selectedPhotos.push(filename);
    }
    state.swapSlotIndex = null;
    renderPhotos();
    renderPreview();
  }

  function renderFrames() {
    frameCountPill.textContent = `${state.frames.length} mẫu khung`;
    if (!state.frames.length) {
      frameGrid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <strong>Chưa có mẫu khung nào</strong>
          Vào <a href="/admin" style="color:var(--accent)">Trang Quản Trị</a> để tải khung PNG và vẽ ô ảnh.
        </div>`;
      return;
    }

    frameGrid.innerHTML = state.frames
      .map((fr) => {
        const active = fr.id === state.selectedFrameId;
        return `
          <div class="frame-card ${active ? "active" : ""}" data-frame-id="${escapeHtml(fr.id)}">
            <div class="frame-thumb-wrap">
              <img src="${fr.image_url}" alt="${escapeHtml(fr.name)}" loading="lazy" />
            </div>
            <div class="frame-card-title" title="${escapeHtml(fr.name)}">${escapeHtml(fr.name)}</div>
            <div class="frame-card-sub">${fr.slots.length} ô ảnh</div>
          </div>
        `;
      })
      .join("");

    frameGrid.querySelectorAll(".frame-card").forEach((card) => {
      card.addEventListener("click", () => {
        const fid = card.getAttribute("data-frame-id");
        if (fid !== state.selectedFrameId) {
          state.selectedFrameId = fid;
          const needed = getRequiredSlotCount();
          if (state.selectedPhotos.length > needed) {
            state.selectedPhotos = state.selectedPhotos.slice(0, needed);
          }
          state.swapSlotIndex = null;
          renderFrames();
          renderPhotos();
          renderPreview();
        }
      });
    });
  }

  function updateExportButton() {
    const needed = getRequiredSlotCount();
    const count = state.selectedPhotos.length;
    const frame = getSelectedFrame();
    const session = getSelectedSession();

    if (state.exporting) {
      btnExport.disabled = true;
      btnExport.textContent = "⏳ Đang ghép ảnh 300 DPI & tạo QR...";
      return;
    }

    if (!frame || !session) {
      btnExport.disabled = true;
      btnExport.textContent = "Chọn lượt chụp & mẫu khung";
      return;
    }

    if (count < needed) {
      btnExport.disabled = true;
      btnExport.textContent = `Chọn thêm ${needed - count} ảnh nữa (${count}/${needed})`;
      return;
    }

    btnExport.disabled = false;
    btnExport.textContent = "✨ XUẤT ẢNH & LẤY MÃ QR";
  }

  // ---------- Real-time HTML5 Canvas Preview ----------

  function drawRoundedRectPath(context, x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    context.beginPath();
    context.moveTo(x + radius, y);
    context.arcTo(x + w, y, x + w, y + h, radius);
    context.arcTo(x + w, y + h, x, y + h, radius);
    context.arcTo(x, y + h, x, y, radius);
    context.arcTo(x, y, x + w, y, radius);
    context.closePath();
  }

  function drawImageCenterCrop(context, img, dx, dy, dw, dh) {
    const imgRatio = img.naturalWidth / img.naturalHeight;
    const slotRatio = dw / dh;
    let sx = 0, sy = 0, sw = img.naturalWidth, sh = img.naturalHeight;
    if (imgRatio > slotRatio) {
      // Photo is wider -> crop left/right equally
      sw = img.naturalHeight * slotRatio;
      sx = (img.naturalWidth - sw) / 2;
    } else {
      // Photo is taller -> crop top/bottom equally
      sh = img.naturalWidth / slotRatio;
      sy = (img.naturalHeight - sh) / 2;
    }
    context.drawImage(img, sx, sy, sw, sh, dx, dy, dw, dh);
  }

  function getCanvasFilterString(filterName) {
    switch (filterName) {
      case "bw":
        return "grayscale(100%) contrast(112%)";
      case "bright":
        return "brightness(108%) saturate(108%) contrast(104%)";
      case "vintage":
        return "sepia(24%) saturate(85%) contrast(106%)";
      default:
        return "none";
    }
  }

  let renderSeq = 0;
  async function renderPreview() {
    const seq = ++renderSeq;
    const cw = previewCanvas.width;
    const ch = previewCanvas.height;
    const frame = getSelectedFrame();
    const session = getSelectedSession();

    ctx.clearRect(0, 0, cw, ch);

    if (!frame) {
      ctx.fillStyle = "#1e293b";
      ctx.fillRect(0, 0, cw, ch);
      ctx.fillStyle = "#94a3b8";
      ctx.font = "bold 20px 'Segoe UI', sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Chưa có mẫu khung", cw / 2, ch / 2);
      return;
    }

    // Background fill
    ctx.fillStyle = frame.bg_color || "#ffffff";
    ctx.fillRect(0, 0, cw, ch);

    // Preload selected photo images + frame overlay in parallel
    const photoMap = new Map();
    if (session) {
      for (const p of session.photos) {
        photoMap.set(p.filename, p.url);
      }
    }

    const photoPromises = frame.slots.map((_, idx) => {
      const fn = state.selectedPhotos[idx];
      if (!fn || !photoMap.has(fn)) return Promise.resolve(null);
      return loadImage(photoMap.get(fn)).catch(() => null);
    });
    const framePromise = loadImage(frame.image_url).catch(() => null);

    const [loadedPhotos, frameImg] = await Promise.all([
      Promise.all(photoPromises),
      framePromise,
    ]);

    if (seq !== renderSeq) return; // superseded by newer render

    // Re-fill clean canvas
    ctx.fillStyle = frame.bg_color || "#ffffff";
    ctx.fillRect(0, 0, cw, ch);

    // Draw slots
    frame.slots.forEach((slot, idx) => {
      const sx = Math.round(slot.x * cw);
      const sy = Math.round(slot.y * ch);
      const sw = Math.max(1, Math.round(slot.w * cw));
      const sh = Math.max(1, Math.round(slot.h * ch));
      const radius = Math.round((slot.border_radius || 0) * (cw / 1200));

      ctx.save();
      if (radius > 0) {
        drawRoundedRectPath(ctx, sx, sy, sw, sh, radius);
        ctx.clip();
      } else {
        ctx.beginPath();
        ctx.rect(sx, sy, sw, sh);
        ctx.clip();
      }

      const img = loadedPhotos[idx];
      if (img) {
        ctx.filter = getCanvasFilterString(state.filter);
        drawImageCenterCrop(ctx, img, sx, sy, sw, sh);
        ctx.filter = "none";
      } else {
        // Placeholder slot
        ctx.fillStyle = "#e2e8f0";
        ctx.fillRect(sx, sy, sw, sh);
        ctx.fillStyle = "#64748b";
        ctx.font = "bold 28px 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(`Ô ${idx + 1}`, sx + sw / 2, sy + sh / 2);
      }
      ctx.restore();
    });

    // Draw transparent PNG frame on top
    if (frameImg) {
      ctx.drawImage(frameImg, 0, 0, cw, ch);
    }

    // Highlight swap slot if active
    if (state.swapSlotIndex !== null && frame.slots[state.swapSlotIndex]) {
      const s = frame.slots[state.swapSlotIndex];
      ctx.save();
      ctx.strokeStyle = "#ec4899";
      ctx.lineWidth = 6;
      ctx.setLineDash([12, 8]);
      ctx.strokeRect(s.x * cw + 3, s.y * ch + 3, s.w * cw - 6, s.h * ch - 6);
      ctx.restore();
    }
  }

  // Click two slots on preview canvas to swap photo order
  previewCanvas.addEventListener("click", (e) => {
    const frame = getSelectedFrame();
    if (!frame || !frame.slots.length) return;
    const rect = previewCanvas.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width;
    const ny = (e.clientY - rect.top) / rect.height;

    const hitIdx = frame.slots.findIndex(
      (s) => nx >= s.x && nx <= s.x + s.w && ny >= s.y && ny <= s.y + s.h
    );
    if (hitIdx === -1 || hitIdx >= state.selectedPhotos.length) {
      state.swapSlotIndex = null;
      previewHint.textContent = "💡 Mẹo: Bấm vào 2 ô ảnh trên khung để đổi vị trí cho nhau";
      renderPreview();
      return;
    }

    if (state.swapSlotIndex === null) {
      state.swapSlotIndex = hitIdx;
      previewHint.textContent = `🔄 Đang chọn Ô ${hitIdx + 1} — hãy bấm vào ô ảnh khác để đổi chỗ!`;
      renderPreview();
    } else if (state.swapSlotIndex === hitIdx) {
      state.swapSlotIndex = null;
      previewHint.textContent = "💡 Mẹo: Bấm vào 2 ô ảnh trên khung để đổi vị trí cho nhau";
      renderPreview();
    } else {
      const a = state.swapSlotIndex;
      const b = hitIdx;
      const tmp = state.selectedPhotos[a];
      state.selectedPhotos[a] = state.selectedPhotos[b];
      state.selectedPhotos[b] = tmp;
      state.swapSlotIndex = null;
      previewHint.textContent = `✅ Đã đổi vị trí Ô ${a + 1} và Ô ${b + 1}!`;
      renderPhotos();
      renderPreview();
    }
  });

  // ---------- Actions ----------

  btnAutoPick.addEventListener("click", () => {
    const session = getSelectedSession();
    if (!session || !session.photos.length) return;
    const needed = getRequiredSlotCount();
    state.selectedPhotos = session.photos.slice(0, needed).map((p) => p.filename);
    state.swapSlotIndex = null;
    renderPhotos();
    renderPreview();
  });

  btnClearPick.addEventListener("click", () => {
    state.selectedPhotos = [];
    state.swapSlotIndex = null;
    renderPhotos();
    renderPreview();
  });

  filterRow.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.filter = btn.getAttribute("data-filter") || "none";
      filterRow.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderPreview();
    });
  });

  btnRefresh.addEventListener("click", async () => {
    await Promise.all([fetchSessions(false), fetchFrames()]);
    showToast("🔄 Đã làm mới danh sách ảnh và khung!");
  });

  btnUploadPhotos.addEventListener("click", () => {
    uploadPhotosInput.click();
  });

  uploadPhotosInput.addEventListener("change", async () => {
    const files = Array.from(uploadPhotosInput.files || []);
    if (!files.length) return;

    const origText = btnUploadPhotos.textContent;
    btnUploadPhotos.disabled = true;
    btnUploadPhotos.textContent = `⏳ Đang tải ${files.length} ảnh...`;

    try {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      const res = await fetch("/api/upload-photos", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tải ảnh lên");

      await fetchSessions(false);
      state.selectedSessionId = data.session_id;
      const needed = getRequiredSlotCount();
      state.selectedPhotos = (data.files || []).slice(0, needed);
      state.swapSlotIndex = null;
      renderSessions();
      renderPhotos();
      await renderPreview();
      showToast(`✅ Đã tải lên ${data.photo_count} ảnh thành công!`);
    } catch (err) {
      showToast("❌ Lỗi tải ảnh: " + err.message);
    } finally {
      uploadPhotosInput.value = "";
      btnUploadPhotos.disabled = false;
      btnUploadPhotos.textContent = origText;
    }
  });

  btnExport.addEventListener("click", async () => {
    const frame = getSelectedFrame();
    const session = getSelectedSession();
    const needed = getRequiredSlotCount();
    if (!frame || !session || state.selectedPhotos.length < needed) return;

    state.exporting = true;
    updateExportButton();

    try {
      const res = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: session.id,
          frame_id: frame.id,
          photos: state.selectedPhotos.slice(0, needed),
          filter: state.filter,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Không thể xuất ảnh");
      }

      exportResultImg.src = data.image_url;
      exportQrImg.src = data.qr_data_uri;
      exportQrUrl.textContent = data.qr_url;
      btnDirectDownload.href = data.download_url;
      exportModal.classList.remove("hidden");
    } catch (err) {
      showToast("❌ Lỗi: " + err.message);
    } finally {
      state.exporting = false;
      updateExportButton();
    }
  });

  function closeModal() {
    exportModal.classList.add("hidden");
  }

  btnCloseModal.addEventListener("click", closeModal);
  exportModal.addEventListener("click", (e) => {
    if (e.target === exportModal) closeModal();
  });

  btnPrintPhoto.addEventListener("click", () => {
    window.print();
  });

  btnNewTurn.addEventListener("click", () => {
    closeModal();
    state.selectedPhotos = [];
    state.swapSlotIndex = null;
    renderPhotos();
    renderPreview();
  });

  // ---------- Live SSE Updates ----------

  function connectSSE() {
    const es = new EventSource("/api/events");
    es.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "sessions_updated") {
          fetchSessions(true);
        } else if (msg.type === "frames_updated") {
          imageCache.clear();
          fetchFrames();
        } else if (msg.type === "settings_updated") {
          fetchInfo();
        }
      } catch (_) {}
    };
    es.onopen = () => {
      liveStatus.textContent = "Đang theo dõi thư mục ảnh (hot_folder) • Tự động cập nhật";
    };
    es.onerror = () => {
      liveStatus.textContent = "Đang kết nối lại máy chủ...";
    };
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Boot
  (async function init() {
    await fetchInfo();
    await fetchFrames();
    await fetchSessions(false);
    connectSSE();
  })();
})();
