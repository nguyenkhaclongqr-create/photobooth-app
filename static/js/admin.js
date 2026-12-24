(() => {
  let OUT_W = 1200;
  let OUT_H = 1800;

  const SAMPLE_COLORS = [
    "linear-gradient(135deg, #f43f5e, #fb923c)",
    "linear-gradient(135deg, #3b82f6, #8b5cf6)",
    "linear-gradient(135deg, #10b981, #06b6d4)",
    "linear-gradient(135deg, #ec4899, #a855f7)",
    "linear-gradient(135deg, #f59e0b, #ef4444)",
    "linear-gradient(135deg, #6366f1, #0ea5e9)",
  ];

  const CATEGORY_LABELS = {
    daily: "Ngày thường",
    christmas: "Giáng sinh",
    tet: "Tết",
    mid_autumn: "Trung thu",
  };

  const state = {
    editingFrameId: null, // null = creating new frame
    uploadedFile: null, // File object when uploading new/replacement PNG
    previewImageUrl: null, // objectURL or server /frames/... url
    bgColor: "#ffffff",
    slots: [], // [{x, y, w, h, border_radius}] in normalized 0..1 coords
    selectedSlotIdx: -1,
    frames: [],
    adminCategoryFilter: "all",
    packages: [],
    printPackages: [],
    pricingEnabled: true,
    switches: {
      camera_tether_mode: false,
      pricing_enabled: true,
      free_watermark_enabled: false,
    },
    sessions: [],
    boothSessions: [],
    pendingFrameOrders: [],
    printJobs: [],
    awaitingPrintJobs: [],
    printQueueFilter: "pending",
    selectedPrintJobIds: new Set(),
    showSamples: true,
    snapGrid: true,
  };

  // DOM: Admin Auth Gate
  const adminLoginGate = document.getElementById("adminLoginGate");
  const adminAppShell = document.getElementById("adminAppShell");
  const formAdminLogin = document.getElementById("formAdminLogin");
  const adminUsernameInput = document.getElementById("adminUsernameInput");
  const adminPasswordInput = document.getElementById("adminPasswordInput");
  const btnAdminLoginSubmit = document.getElementById("btnAdminLoginSubmit");
  const adminLoginAlert = document.getElementById("adminLoginAlert");
  const adminIdentityPill = document.getElementById("adminIdentityPill");
  const adminStorageBadge = document.getElementById("adminStorageBadge");
  const btnAdminLogout = document.getElementById("btnAdminLogout");

  // DOM: Visual Editor
  const editorModeTitle = document.getElementById("editorModeTitle");
  const editorPackageSlotBadge = document.getElementById("editorPackageSlotBadge");
  const editorSizePill = document.getElementById("editorSizePill");
  const editorStage = document.getElementById("editorStage");
  const stageBgLayer = document.getElementById("stageBgLayer");
  const stageSampleLayer = document.getElementById("stageSampleLayer");
  const stageFrameImg = document.getElementById("stageFrameImg");
  const stageEmptyHint = document.getElementById("stageEmptyHint");
  const stageSlotsLayer = document.getElementById("stageSlotsLayer");

  const chkSamplePhotos = document.getElementById("chkSamplePhotos");
  const chkSnapGrid = document.getElementById("chkSnapGrid");
  const frameNameInput = document.getElementById("frameNameInput");
  const frameCategorySelect = document.getElementById("frameCategorySelect");
  const adminFrameCategoryTabs = document.getElementById("adminFrameCategoryTabs");
  const pngDropzone = document.getElementById("pngDropzone");
  const pngFileInput = document.getElementById("pngFileInput");
  const uploadFileName = document.getElementById("uploadFileName");
  const chkRemoveGreen = document.getElementById("chkRemoveGreen");
  const chromaStatusNote = document.getElementById("chromaStatusNote");
  const frameBgColor = document.getElementById("frameBgColor");
  const frameBgColorText = document.getElementById("frameBgColorText");
  const framePriceInput = document.getElementById("framePriceInput");
  const chkFrameIncludesVideo = document.getElementById("chkFrameIncludesVideo");

  const btnNewFrame = document.getElementById("btnNewFrame");
  const btnAddSlot = document.getElementById("btnAddSlot");
  const btnDuplicateSlot = document.getElementById("btnDuplicateSlot");
  const btnPreset4Slots = document.getElementById("btnPreset4Slots");
  const btnPreset6Slots = document.getElementById("btnPreset6Slots");
  const btnDeleteSlot = document.getElementById("btnDeleteSlot");
  const btnSaveFrame = document.getElementById("btnSaveFrame");

  const inspectorTitle = document.getElementById("inspectorTitle");
  const inpX = document.getElementById("inpX");
  const inpY = document.getElementById("inpY");
  const inpW = document.getElementById("inpW");
  const inpH = document.getElementById("inpH");
  const inpRadius = document.getElementById("inpRadius");
  const slotTotalCount = document.getElementById("slotTotalCount");
  const slotList = document.getElementById("slotList");

  const savedFramesGrid = document.getElementById("savedFramesGrid");
  const savedFramesCount = document.getElementById("savedFramesCount");
  const framesPricingStatusNote = document.getElementById("framesPricingStatusNote");
  const adminPackagesCount = document.getElementById("adminPackagesCount");
  const packagesPricingStatusNote = document.getElementById("packagesPricingStatusNote");
  const adminPackagesTableBody = document.getElementById("adminPackagesTableBody");
  const btnResetDefaultPackages = document.getElementById("btnResetDefaultPackages");
  const btnToggleAddPackageForm = document.getElementById("btnToggleAddPackageForm");
  const formAddShootPackage = document.getElementById("formAddShootPackage");
  const btnCancelAddShootPackage = document.getElementById("btnCancelAddShootPackage");
  const btnSubmitAddShootPackage = document.getElementById("btnSubmitAddShootPackage");
  const newPkgName = document.getElementById("newPkgName");
  const newPkgPrice = document.getElementById("newPkgPrice");
  const newPkgShots = document.getElementById("newPkgShots");
  const newPkgDuration = document.getElementById("newPkgDuration");
  const newPkgCountdown = document.getElementById("newPkgCountdown");
  const newPkgDesc = document.getElementById("newPkgDesc");

  const adminPrintPackagesCount = document.getElementById("adminPrintPackagesCount");
  const adminPrintPackagesTableBody = document.getElementById("adminPrintPackagesTableBody");
  const btnToggleAddPrintPackageForm = document.getElementById("btnToggleAddPrintPackageForm");
  const btnResetDefaultPrintPackages = document.getElementById("btnResetDefaultPrintPackages");
  const formAddPrintPackage = document.getElementById("formAddPrintPackage");
  const btnCancelAddPrintPackage = document.getElementById("btnCancelAddPrintPackage");
  const btnSubmitAddPrintPackage = document.getElementById("btnSubmitAddPrintPackage");
  const newPrintName = document.getElementById("newPrintName");
  const newPrintCopies = document.getElementById("newPrintCopies");
  const newPrintPrice = document.getElementById("newPrintPrice");
  const newPrintDesc = document.getElementById("newPrintDesc");

  const btnMockShootTop = document.getElementById("btnMockShootTop");
  const btnMockShootPanel = document.getElementById("btnMockShootPanel");
  const btnRefreshSessionsAdmin = document.getElementById("btnRefreshSessionsAdmin");
  const hotFolderPathText = document.getElementById("hotFolderPathText");
  const adminSessionList = document.getElementById("adminSessionList");

  // DOM: Mall Booth Sessions & Batch Print Queue
  const btnCreateBoothSessionTop = document.getElementById("btnCreateBoothSessionTop");
  const btnCreateBoothSessionPanel = document.getElementById("btnCreateBoothSessionPanel");
  const btnRefreshBoothSessions = document.getElementById("btnRefreshBoothSessions");
  const waitingPaySessionsBadge = document.getElementById("waitingPaySessionsBadge");
  const adminBoothSessionsList = document.getElementById("adminBoothSessionsList");
  const pendingFrameOrdersCount = document.getElementById("pendingFrameOrdersCount");
  const adminFrameOrdersList = document.getElementById("adminFrameOrdersList");
  const newBoothSessionBanner = document.getElementById("newBoothSessionBanner");
  const newBoothSessionTitle = document.getElementById("newBoothSessionTitle");
  const newBoothSessionSub = document.getElementById("newBoothSessionSub");
  const btnOpenNewBoothKiosk = document.getElementById("btnOpenNewBoothKiosk");
  const btnCopyNewBoothUrl = document.getElementById("btnCopyNewBoothUrl");
  const btnDismissBoothBanner = document.getElementById("btnDismissBoothBanner");

  const printQueuePendingBadge = document.getElementById("printQueuePendingBadge");
  const printQueueCountPill = document.getElementById("printQueueCountPill");
  const printQueueFilterTabs = document.getElementById("printQueueFilterTabs");
  const chkSelectAllPrintJobs = document.getElementById("chkSelectAllPrintJobs");
  const btnRefreshPrintQueue = document.getElementById("btnRefreshPrintQueue");
  const btnExportPrintZip = document.getElementById("btnExportPrintZip");
  const btnMarkPrintedBulk = document.getElementById("btnMarkPrintedBulk");
  const printQueueList = document.getElementById("printQueueList");
  const awaitingPrintCountPill = document.getElementById("awaitingPrintCountPill");
  const awaitingPrintQueueList = document.getElementById("awaitingPrintQueueList");
  const revShootAmount = document.getElementById("revShootAmount");
  const revShootCount = document.getElementById("revShootCount");
  const revPrintAmount = document.getElementById("revPrintAmount");
  const revPrintCount = document.getElementById("revPrintCount");
  const revTotalAmount = document.getElementById("revTotalAmount");

  const lanAutoUrl = document.getElementById("lanAutoUrl");
  const settingStudioName = document.getElementById("settingStudioName");
  const settingPublicUrl = document.getElementById("settingPublicUrl");
  const btnSaveSettings = document.getElementById("btnSaveSettings");

  // DOM: 3 Master Switches & Tether Mode
  const cardSwitchTether = document.getElementById("cardSwitchTether");
  const cardSwitchPricing = document.getElementById("cardSwitchPricing");
  const cardSwitchWatermark = document.getElementById("cardSwitchWatermark");
  const chkTetherMode = document.getElementById("chkTetherMode");
  const chkPricingEnabled = document.getElementById("chkPricingEnabled");
  const chkFreeWatermark = document.getElementById("chkFreeWatermark");
  const tetherSwitchStatusText = document.getElementById("tetherSwitchStatusText");
  const pricingSwitchStatusText = document.getElementById("pricingSwitchStatusText");
  const watermarkSwitchStatusText = document.getElementById("watermarkSwitchStatusText");
  const freeModeWarningBanner = document.getElementById("freeModeWarningBanner");
  const btnQuickReenablePricing = document.getElementById("btnQuickReenablePricing");

  const tetherHeroBox = document.getElementById("tetherHeroBox");
  const tetherModeHeadline = document.getElementById("tetherModeHeadline");
  const tetherSwitchLabel = document.getElementById("tetherSwitchLabel");
  const tetherWatcherPill = document.getElementById("tetherWatcherPill");
  const tetherConnVal = document.getElementById("tetherConnVal");
  const tetherPhotoProgress = document.getElementById("tetherPhotoProgress");
  const tetherVideoStatus = document.getElementById("tetherVideoStatus");
  const tetherFrameSelect = document.getElementById("tetherFrameSelect");
  const tetherLabelInput = document.getElementById("tetherLabelInput");
  const tetherLimitInput = document.getElementById("tetherLimitInput");
  const btnNewTetherSession = document.getElementById("btnNewTetherSession");
  const tetherActiveIdLabel = document.getElementById("tetherActiveIdLabel");
  const tetherPhotosGrid = document.getElementById("tetherPhotosGrid");
  const tetherVideoPreviewWrap = document.getElementById("tetherVideoPreviewWrap");
  const tetherAdminVideo = document.getElementById("tetherAdminVideo");
  const tetherTokenInput = document.getElementById("tetherTokenInput");
  const btnToggleTokenVis = document.getElementById("btnToggleTokenVis");
  const btnCopyTetherToken = document.getElementById("btnCopyTetherToken");
  const btnRotateTetherToken = document.getElementById("btnRotateTetherToken");
  const watcherCmdHint = document.getElementById("watcherCmdHint");
  const tetherQrSessionTitle = document.getElementById("tetherQrSessionTitle");
  const tetherQrBox = document.getElementById("tetherQrBox");
  const tetherQrImg = document.getElementById("tetherQrImg");
  const tetherQrUrl = document.getElementById("tetherQrUrl");
  const btnOpenTetherAlbum = document.getElementById("btnOpenTetherAlbum");

  const toastEl = document.getElementById("toast");
  let toastTimer = null;

  function parseStrictBool(val, fallback = false) {
    if (typeof val === "boolean") return val;
    if (typeof val === "number") return val !== 0;
    if (typeof val === "string") {
      const s = val.trim().toLowerCase();
      if (["true", "1", "yes", "on"].includes(s)) return true;
      if (["false", "0", "no", "off"].includes(s)) return false;
    }
    return Boolean(fallback);
  }

  const ADMIN_FRAME_UPLOAD_TIMEOUT_MS = 60000;
  let frameUploadInFlight = false;

  function setButtonSpinnerLabel(btn, busy, labelText) {
    if (!btn) return;
    btn.replaceChildren();
    if (busy) {
      const sp = document.createElement("span");
      sp.className = "admin-inline-spinner";
      sp.setAttribute("aria-hidden", "true");
      btn.append(sp, document.createTextNode(" " + labelText));
    } else {
      btn.textContent = labelText;
    }
  }

  function setFrameUploadControlsLocked(locked, buttonText = null) {
    frameUploadInFlight = Boolean(locked);
    if (btnSaveFrame) {
      btnSaveFrame.disabled = Boolean(locked);
      if (buttonText !== null) {
        setButtonSpinnerLabel(btnSaveFrame, Boolean(locked), buttonText);
      }
    }
    if (pngFileInput) pngFileInput.disabled = Boolean(locked);
    if (chkRemoveGreen) chkRemoveGreen.disabled = Boolean(locked);
    if (pngDropzone) pngDropzone.classList.toggle("is-busy", Boolean(locked));
  }

  async function adminFetchWithTimeout(url, options = {}, timeoutMs = 15000) {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      try {
        controller.abort(new Error(`timeout_${timeoutMs}ms`));
      } catch (_) {
        controller.abort();
      }
    }, timeoutMs);
    try {
      const mergedHeaders = {
        "Cache-Control": "no-store",
        ...(options.headers || {}),
      };
      return await fetch(url, {
        cache: "no-store",
        ...options,
        headers: mergedHeaders,
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timer);
    }
  }

  // Polling scheduler state (chained setTimeout — ZERO setInterval overlap, visibility pause, 502/503 backoff)
  const ADMIN_POLL_NORMAL_MS = 12000;
  const ADMIN_POLL_BACKOFF_1_MS = 20000;
  const ADMIN_POLL_BACKOFF_MAX_MS = 30000;
  let adminPollTimer = null;
  let adminPollActive = false;
  let isPolling = false;
  let pollFailStreak = 0;
  let sseSource = null;

  function clearAdminPollTimeout() {
    if (adminPollTimer) {
      clearTimeout(adminPollTimer);
      adminPollTimer = null;
    }
  }

  function stopAdminPolling() {
    adminPollActive = false;
    pollFailStreak = 0;
    clearAdminPollTimeout();
    if (sseSource) {
      try {
        sseSource.close();
      } catch (_) {}
      sseSource = null;
      sseStarted = false;
    }
  }

  function handleAdminAuthError(status) {
    if (status === 401 || status === 403) {
      stopAdminPolling();
      adminAppShell.classList.add("hidden");
      adminLoginGate.classList.remove("hidden");
      adminLoginAlert.textContent = "⚠️ Phiên đăng nhập Admin đã hết hạn, vui lòng đăng nhập lại.";
      adminLoginAlert.classList.remove("hidden");
      showToast("⚠️ Phiên đăng nhập Admin đã hết hạn, vui lòng đăng nhập lại");
      return true;
    }
    return false;
  }

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2800);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ---------- Tabs ----------
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-tab");
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
      document.getElementById(`tab-${target}`).classList.remove("hidden");
    });
  });

  // ---------- Snap & Clamp Helpers ----------
  function snapPx(val, enabled) {
    return enabled ? Math.round(val / 10) * 10 : Math.round(val);
  }

  function clampSlot(s) {
    s.w = Math.max(40 / OUT_W, Math.min(1, s.w));
    s.h = Math.max(40 / OUT_H, Math.min(1, s.h));
    s.x = Math.max(0, Math.min(1 - s.w, s.x));
    s.y = Math.max(0, Math.min(1 - s.h, s.y));
    return s;
  }

  // ---------- Render Editor Stage ----------
  function syncEditorStageDimensions(w, h) {
    OUT_W = Number(w) <= 700 ? 600 : 1200;
    OUT_H = Number(h) || 1800;
    const isStrip = OUT_W <= 700;
    editorStage.style.aspectRatio = isStrip ? "1 / 3" : "2 / 3";
    editorStage.style.maxWidth = isStrip ? "230px" : "420px";
    editorSizePill.textContent = isStrip ? "Khổ chuẩn 600×1800px (2×6 Strip)" : "Khổ chuẩn 1200×1800px (4×6)";
    inpX.max = String(OUT_W);
    inpW.max = String(OUT_W);
    inpY.max = String(OUT_H);
    inpH.max = String(OUT_H);
  }

  function renderStage() {
    stageBgLayer.style.backgroundColor = state.showSamples ? state.bgColor : "transparent";
    if (editorPackageSlotBadge) {
      const holeCnt = Array.isArray(state.slots) ? state.slots.length : 0;
      editorPackageSlotBadge.textContent = `📦 Áp dụng cho gói ${holeCnt} ảnh`;
    }

    if (state.previewImageUrl) {
      stageFrameImg.src = state.previewImageUrl;
      stageFrameImg.classList.add("visible");
      stageEmptyHint.classList.add("hidden");
    } else {
      stageFrameImg.src = "";
      stageFrameImg.classList.remove("visible");
      stageEmptyHint.classList.remove("hidden");
    }

    // Sample photos underneath PNG frame
    if (state.showSamples) {
      stageSampleLayer.innerHTML = state.slots
        .map((s, idx) => {
          const bg = SAMPLE_COLORS[idx % SAMPLE_COLORS.length];
          const rad = Math.round((s.border_radius || 0) * (editorStage.clientWidth / OUT_W));
          return `
            <div class="sample-slot-fill" style="
              left:${s.x * 100}%;
              top:${s.y * 100}%;
              width:${s.w * 100}%;
              height:${s.h * 100}%;
              background:${bg};
              border-radius:${rad}px;
            ">📸 ${idx + 1}</div>
          `;
        })
        .join("");
    } else {
      stageSampleLayer.innerHTML = "";
    }

    // Interactive slot boxes above PNG
    stageSlotsLayer.innerHTML = state.slots
      .map((s, idx) => {
        const isSel = idx === state.selectedSlotIdx;
        const pw = Math.round(s.w * OUT_W);
        const ph = Math.round(s.h * OUT_H);
        return `
          <div class="slot-box ${isSel ? "selected" : ""}" data-idx="${idx}" style="
            left:${s.x * 100}%;
            top:${s.y * 100}%;
            width:${s.w * 100}%;
            height:${s.h * 100}%;
          ">
            <span class="slot-tag">Ô ${idx + 1}</span>
            <span class="slot-dim">${pw}×${ph}</span>
            <div class="resize-handle" data-dir="nw"></div>
            <div class="resize-handle" data-dir="n"></div>
            <div class="resize-handle" data-dir="ne"></div>
            <div class="resize-handle" data-dir="e"></div>
            <div class="resize-handle" data-dir="se"></div>
            <div class="resize-handle" data-dir="s"></div>
            <div class="resize-handle" data-dir="sw"></div>
            <div class="resize-handle" data-dir="w"></div>
          </div>
        `;
      })
      .join("");

    renderInspector();
    renderSlotList();
  }

  function renderInspector() {
    const idx = state.selectedSlotIdx;
    const valid = idx >= 0 && idx < state.slots.length;
    [inpX, inpY, inpW, inpH, inpRadius].forEach((el) => (el.disabled = !valid));
    btnDuplicateSlot.disabled = !valid;
    btnDeleteSlot.disabled = !valid;

    if (!valid) {
      inspectorTitle.textContent = "Chưa chọn ô ảnh nào (bấm vào ô trên khung để chỉnh)";
      inpX.value = inpY.value = inpW.value = inpH.value = inpRadius.value = "";
      return;
    }

    const s = state.slots[idx];
    inspectorTitle.textContent = `Đang chọn: Ô ảnh #${idx + 1}`;
    inpX.value = Math.round(s.x * OUT_W);
    inpY.value = Math.round(s.y * OUT_H);
    inpW.value = Math.round(s.w * OUT_W);
    inpH.value = Math.round(s.h * OUT_H);
    inpRadius.value = s.border_radius || 0;
  }

  function renderSlotList() {
    slotTotalCount.textContent = String(state.slots.length);
    if (!state.slots.length) {
      slotList.innerHTML = `<div style="color:var(--text-muted); font-size:13px; padding:10px 0;">Chưa có ô ảnh nào. Hãy bấm <strong>"➕ Thêm ô ảnh"</strong>!</div>`;
      return;
    }

    slotList.innerHTML = state.slots
      .map((s, idx) => {
        const sel = idx === state.selectedSlotIdx;
        const x = Math.round(s.x * OUT_W);
        const y = Math.round(s.y * OUT_H);
        const w = Math.round(s.w * OUT_W);
        const h = Math.round(s.h * OUT_H);
        return `
          <div class="slot-list-item ${sel ? "selected" : ""}" data-idx="${idx}">
            <div>
              <strong>Ô #${idx + 1}</strong>
              <span style="font-size:12px; color:var(--text-muted); margin-left:8px;">X:${x}, Y:${y} • ${w}×${h}px</span>
            </div>
            <div style="display:flex; gap:6px;">
              <button class="btn btn-sm btn-ghost" data-move="up" data-idx="${idx}" title="Lên trước" ${idx === 0 ? "disabled" : ""}>▲</button>
              <button class="btn btn-sm btn-ghost" data-move="down" data-idx="${idx}" title="Xuống sau" ${idx === state.slots.length - 1 ? "disabled" : ""}>▼</button>
              <button class="btn btn-sm btn-danger" data-del="${idx}" title="Xóa ô">✕</button>
            </div>
          </div>
        `;
      })
      .join("");

    slotList.querySelectorAll(".slot-list-item").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target.closest("button")) return;
        state.selectedSlotIdx = Number(row.getAttribute("data-idx"));
        renderStage();
      });
    });

    slotList.querySelectorAll("button[data-move]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const i = Number(btn.getAttribute("data-idx"));
        const dir = btn.getAttribute("data-move");
        const j = dir === "up" ? i - 1 : i + 1;
        if (j < 0 || j >= state.slots.length) return;
        const tmp = state.slots[i];
        state.slots[i] = state.slots[j];
        state.slots[j] = tmp;
        state.selectedSlotIdx = j;
        renderStage();
      });
    });

    slotList.querySelectorAll("button[data-del]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const i = Number(btn.getAttribute("data-del"));
        state.slots.splice(i, 1);
        if (state.selectedSlotIdx >= state.slots.length) {
          state.selectedSlotIdx = state.slots.length - 1;
        }
        renderStage();
      });
    });
  }

  // ---------- Pointer Drag & 8-Handle Resize ----------
  let dragState = null;

  stageSlotsLayer.addEventListener("pointerdown", (e) => {
    const handleEl = e.target.closest(".resize-handle");
    const boxEl = e.target.closest(".slot-box");
    if (!boxEl) {
      state.selectedSlotIdx = -1;
      renderStage();
      return;
    }

    e.preventDefault();
    const idx = Number(boxEl.getAttribute("data-idx"));
    state.selectedSlotIdx = idx;
    const slot = state.slots[idx];
    const stageRect = editorStage.getBoundingClientRect();

    dragState = {
      mode: handleEl ? "resize" : "move",
      dir: handleEl ? handleEl.getAttribute("data-dir") : null,
      idx,
      startClientX: e.clientX,
      startClientY: e.clientY,
      stageW: stageRect.width,
      stageH: stageRect.height,
      orig: { x: slot.x, y: slot.y, w: slot.w, h: slot.h },
    };

    stageSlotsLayer.setPointerCapture(e.pointerId);
    renderStage();
  });

  stageSlotsLayer.addEventListener("pointermove", (e) => {
    if (!dragState) return;
    e.preventDefault();
    const dx = (e.clientX - dragState.startClientX) / dragState.stageW;
    const dy = (e.clientY - dragState.startClientY) / dragState.stageH;
    const o = dragState.orig;
    const s = state.slots[dragState.idx];
    const snap = state.snapGrid && !e.altKey;
    const minW = 50 / OUT_W;
    const minH = 50 / OUT_H;

    if (dragState.mode === "move") {
      let nx = o.x + dx;
      let ny = o.y + dy;
      nx = snapPx(nx * OUT_W, snap) / OUT_W;
      ny = snapPx(ny * OUT_H, snap) / OUT_H;
      s.x = Math.max(0, Math.min(1 - o.w, nx));
      s.y = Math.max(0, Math.min(1 - o.h, ny));
    } else {
      const dir = dragState.dir;
      let left = o.x;
      let top = o.y;
      let right = o.x + o.w;
      let bottom = o.y + o.h;

      if (dir.includes("e")) {
        right = snapPx((o.x + o.w + dx) * OUT_W, snap) / OUT_W;
        right = Math.max(left + minW, Math.min(1, right));
      }
      if (dir.includes("s")) {
        bottom = snapPx((o.y + o.h + dy) * OUT_H, snap) / OUT_H;
        bottom = Math.max(top + minH, Math.min(1, bottom));
      }
      if (dir.includes("w")) {
        left = snapPx((o.x + dx) * OUT_W, snap) / OUT_W;
        left = Math.max(0, Math.min(right - minW, left));
      }
      if (dir.includes("n")) {
        top = snapPx((o.y + dy) * OUT_H, snap) / OUT_H;
        top = Math.max(0, Math.min(bottom - minH, top));
      }

      s.x = left;
      s.y = top;
      s.w = right - left;
      s.h = bottom - top;
    }

    renderStage();
  });

  function endDrag(e) {
    if (!dragState) return;
    try {
      stageSlotsLayer.releasePointerCapture(e.pointerId);
    } catch (_) {}
    dragState = null;
  }

  stageSlotsLayer.addEventListener("pointerup", endDrag);
  stageSlotsLayer.addEventListener("pointercancel", endDrag);

  // Keyboard Nudge & Delete
  document.addEventListener("keydown", (e) => {
    if (document.activeElement && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
      return;
    }
    if (state.selectedSlotIdx < 0 || state.selectedSlotIdx >= state.slots.length) return;
    const s = state.slots[state.selectedSlotIdx];
    const step = e.shiftKey ? 10 : 2;
    let handled = true;

    if (e.key === "ArrowLeft") s.x -= step / OUT_W;
    else if (e.key === "ArrowRight") s.x += step / OUT_W;
    else if (e.key === "ArrowUp") s.y -= step / OUT_H;
    else if (e.key === "ArrowDown") s.y += step / OUT_H;
    else if (e.key === "Delete" || e.key === "Backspace") {
      state.slots.splice(state.selectedSlotIdx, 1);
      state.selectedSlotIdx = Math.min(state.selectedSlotIdx, state.slots.length - 1);
      renderStage();
      e.preventDefault();
      return;
    } else {
      handled = false;
    }

    if (handled) {
      e.preventDefault();
      clampSlot(s);
      renderStage();
    }
  });

  // Inspector Numeric Inputs
  function syncFromInspector() {
    if (state.selectedSlotIdx < 0) return;
    const s = state.slots[state.selectedSlotIdx];
    s.x = (Number(inpX.value) || 0) / OUT_W;
    s.y = (Number(inpY.value) || 0) / OUT_H;
    s.w = (Number(inpW.value) || 100) / OUT_W;
    s.h = (Number(inpH.value) || 100) / OUT_H;
    s.border_radius = Math.max(0, Math.min(100, Number(inpRadius.value) || 0));
    clampSlot(s);
    renderStage();
  }
  [inpX, inpY, inpW, inpH, inpRadius].forEach((inp) => inp.addEventListener("change", syncFromInspector));

  // ---------- Editor Toolbar & File Upload ----------
  chkSamplePhotos.addEventListener("change", () => {
    state.showSamples = chkSamplePhotos.checked;
    renderStage();
  });

  chkSnapGrid.addEventListener("change", () => {
    state.snapGrid = chkSnapGrid.checked;
  });

  frameBgColor.addEventListener("input", () => {
    state.bgColor = frameBgColor.value;
    frameBgColorText.textContent = state.bgColor;
    renderStage();
  });

  let previewProcessSeq = 0;

  async function processUploadedFilePreview(file) {
    if (!file) return;
    const seq = ++previewProcessSeq;
    chromaStatusNote.className = "chroma-status-note is-loading";
    chromaStatusNote.replaceChildren();
    const sp = document.createElement("span");
    sp.className = "admin-inline-spinner";
    sp.setAttribute("aria-hidden", "true");
    chromaStatusNote.append(
      sp,
      document.createTextNode(" Đang xử lý ảnh khung (xóa nền xanh #00FF00 & nhận diện ô ảnh), vui lòng đợi...")
    );
    setFrameUploadControlsLocked(true, "Đang xử lý ảnh khung...");

    const fd = new FormData();
    fd.append("file", file);
    fd.append("remove_green", chkRemoveGreen.checked ? "true" : "false");

    try {
      const res = await adminFetchWithTimeout(
        "/api/frames/preview-process",
        { method: "POST", body: fd },
        ADMIN_FRAME_UPLOAD_TIMEOUT_MS
      );
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      if (seq !== previewProcessSeq) return;
      if (!res.ok) throw new Error(data.detail || "Không thể xử lý ảnh khung");

      state.previewImageUrl = data.preview_data_url;
      syncEditorStageDimensions(data.width || 1200, data.height || 1800);

      // Turn off sample photos overlay so Admin clearly sees the grey-white checkerboard through transparent holes
      state.showSamples = false;
      chkSamplePhotos.checked = false;

      const detected = Array.isArray(data.detected_slots) ? data.detected_slots : [];
      if (detected.length > 0) {
        state.slots = detected.map((s) =>
          clampSlot({
            x: Number(s.x),
            y: Number(s.y),
            w: Number(s.w),
            h: Number(s.h),
            border_radius: Number(s.border_radius || 0),
          })
        );
        state.selectedSlotIdx = 0;
      }

      if (data.chroma_applied) {
        chromaStatusNote.className = "chroma-status-note success";
        chromaStatusNote.textContent = `✅ Đã xóa nền xanh lá (#00FF00) thành trong suốt • Tự nhận diện ${detected.length} ô ảnh! Kiểm tra nền caro xám-trắng bên trái.`;
        showToast(`✅ Đã xóa nền xanh & nhận diện ${detected.length} ô ảnh!`);
      } else if (detected.length > 0) {
        chromaStatusNote.className = "chroma-status-note success";
        chromaStatusNote.textContent = `✅ Khung PNG trong suốt sẵn (giữ nguyên) • Tự nhận diện ${detected.length} ô ảnh!`;
        showToast(`✅ Đã nhận diện ${detected.length} ô ảnh trên khung PNG!`);
      } else {
        chromaStatusNote.className = "chroma-status-note";
        chromaStatusNote.textContent = "ℹ️ Không phát hiện ô xanh #00FF00 tự động — bạn có thể thêm hoặc kéo chỉnh ô ảnh bằng chuột.";
      }

      renderStage();
    } catch (err) {
      if (seq !== previewProcessSeq) return;
      const isTimeout = err && (String(err.message || "").includes("timeout_") || err.name === "AbortError");
      const msg = isTimeout
        ? "Quá thời gian xử lý (60 giây) — máy chủ đang bận, vui lòng thử chọn lại ảnh nhỏ hơn."
        : (err && err.message) || "Không thể xử lý ảnh khung";
      chromaStatusNote.className = "chroma-status-note";
      chromaStatusNote.textContent = "⚠️ " + msg;
      showToast("❌ Lỗi xử lý khung: " + msg);
    } finally {
      if (seq === previewProcessSeq) {
        setFrameUploadControlsLocked(
          false,
          state.editingFrameId ? "💾 CẬP NHẬT KHUNG ẢNH" : "💾 LƯU KHUNG ẢNH MỚI"
        );
      }
    }
  }

  function handleSelectedFile(file) {
    if (!file) return;
    state.uploadedFile = file;
    state.previewImageUrl = URL.createObjectURL(file);
    uploadFileName.textContent = `Đã chọn: ${file.name}`;
    if (!frameNameInput.value.trim()) {
      frameNameInput.value = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
    }
    renderStage();
    processUploadedFilePreview(file);
  }

  chkRemoveGreen.addEventListener("change", () => {
    if (state.uploadedFile) {
      processUploadedFilePreview(state.uploadedFile);
    }
  });

  pngDropzone.addEventListener("click", () => pngFileInput.click());
  pngFileInput.addEventListener("change", () => {
    if (pngFileInput.files && pngFileInput.files[0]) {
      handleSelectedFile(pngFileInput.files[0]);
    }
  });
  pngDropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    pngDropzone.classList.add("dragover");
  });
  pngDropzone.addEventListener("dragleave", () => pngDropzone.classList.remove("dragover"));
  pngDropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    pngDropzone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleSelectedFile(e.dataTransfer.files[0]);
    }
  });

  // ---------- Slot Actions ----------
  btnAddSlot.addEventListener("click", () => {
    const offset = (state.slots.length % 5) * 0.04;
    const newSlot = clampSlot({
      x: 0.08 + offset,
      y: 0.06 + offset,
      w: 0.42,
      h: 0.37,
      border_radius: 0,
    });
    state.slots.push(newSlot);
    state.selectedSlotIdx = state.slots.length - 1;
    renderStage();
  });

  btnDuplicateSlot.addEventListener("click", () => {
    if (state.selectedSlotIdx < 0) return;
    const src = state.slots[state.selectedSlotIdx];
    const copy = clampSlot({
      x: Math.min(1 - src.w, src.x + 0.04),
      y: Math.min(1 - src.h, src.y + 0.04),
      w: src.w,
      h: src.h,
      border_radius: src.border_radius || 0,
    });
    state.slots.push(copy);
    state.selectedSlotIdx = state.slots.length - 1;
    renderStage();
  });

  btnPreset4Slots.addEventListener("click", () => {
    state.slots = [
      { x: 70 / OUT_W, y: 90 / OUT_H, w: 505 / OUT_W, h: 675 / OUT_H, border_radius: 0 },
      { x: 625 / OUT_W, y: 90 / OUT_H, w: 505 / OUT_W, h: 675 / OUT_H, border_radius: 0 },
      { x: 70 / OUT_W, y: 815 / OUT_H, w: 505 / OUT_W, h: 675 / OUT_H, border_radius: 0 },
      { x: 625 / OUT_W, y: 815 / OUT_H, w: 505 / OUT_W, h: 675 / OUT_H, border_radius: 0 },
    ];
    state.selectedSlotIdx = 0;
    renderStage();
    showToast("⚡ Đã tạo nhanh 4 ô chuẩn 2×2 — bạn có thể kéo chỉnh thêm bằng chuột!");
  });

  btnPreset6Slots.addEventListener("click", () => {
    state.slots = [
      { x: 70 / OUT_W, y: 75 / OUT_H, w: 505 / OUT_W, h: 455 / OUT_H, border_radius: 0 },
      { x: 625 / OUT_W, y: 75 / OUT_H, w: 505 / OUT_W, h: 455 / OUT_H, border_radius: 0 },
      { x: 70 / OUT_W, y: 565 / OUT_H, w: 505 / OUT_W, h: 455 / OUT_H, border_radius: 0 },
      { x: 625 / OUT_W, y: 565 / OUT_H, w: 505 / OUT_W, h: 455 / OUT_H, border_radius: 0 },
      { x: 70 / OUT_W, y: 1055 / OUT_H, w: 505 / OUT_W, h: 455 / OUT_H, border_radius: 0 },
      { x: 625 / OUT_W, y: 1055 / OUT_H, w: 505 / OUT_W, h: 455 / OUT_H, border_radius: 0 },
    ];
    state.selectedSlotIdx = 0;
    renderStage();
    showToast("⚡ Đã tạo nhanh 6 ô chuẩn 2×3!");
  });

  btnDeleteSlot.addEventListener("click", () => {
    if (state.selectedSlotIdx < 0) return;
    state.slots.splice(state.selectedSlotIdx, 1);
    state.selectedSlotIdx = Math.min(state.selectedSlotIdx, state.slots.length - 1);
    renderStage();
  });

  function resetEditorToNew() {
    state.editingFrameId = null;
    state.uploadedFile = null;
    state.previewImageUrl = null;
    state.bgColor = "#ffffff";
    state.slots = [];
    state.selectedSlotIdx = -1;

    editorModeTitle.textContent = "Tạo mẫu khung ảnh mới";
    btnSaveFrame.textContent = "💾 LƯU KHUNG ẢNH MỚI";
    frameNameInput.value = "";
    frameCategorySelect.value = "daily";
    syncEditorStageDimensions(1200, 1800);
    frameBgColor.value = "#ffffff";
    frameBgColorText.textContent = "#ffffff";
    framePriceInput.value = "0";
    chkFrameIncludesVideo.checked = false;
    chkRemoveGreen.checked = true;
    chromaStatusNote.className = "chroma-status-note";
    chromaStatusNote.textContent =
      "Tự động đục lỗ trong suốt (RGBA .PNG) các ô xanh lá & căn sẵn tọa độ ô ảnh; khung PNG trong suốt sẵn vẫn giữ nguyên.";
    uploadFileName.textContent = "Hỗ trợ PNG trong suốt sẵn hoặc khung JPG/PNG có ô xanh lá (#00FF00)";
    pngFileInput.value = "";
    renderStage();
    renderSavedFrames();
  }

  btnNewFrame.addEventListener("click", resetEditorToNew);

  function loadFrameIntoEditor(fr) {
    state.editingFrameId = fr.id;
    state.uploadedFile = null;
    state.previewImageUrl = fr.image_url;
    state.bgColor = fr.bg_color || "#ffffff";
    state.slots = (fr.slots || []).map((s) => ({
      x: Number(s.x),
      y: Number(s.y),
      w: Number(s.w),
      h: Number(s.h),
      border_radius: Number(s.border_radius || 0),
    }));
    state.selectedSlotIdx = state.slots.length ? 0 : -1;

    editorModeTitle.textContent = `Đang chỉnh sửa khung: ${fr.name}`;
    btnSaveFrame.textContent = "💾 CẬP NHẬT KHUNG ẢNH";
    frameNameInput.value = fr.name;
    frameCategorySelect.value = fr.category || "daily";
    syncEditorStageDimensions(fr.width || 1200, fr.height || 1800);
    frameBgColor.value = state.bgColor;
    frameBgColorText.textContent = state.bgColor;
    framePriceInput.value = String(fr.price || 0);
    chkFrameIncludesVideo.checked = Boolean(fr.includes_video);
    const srcLabel = fr.storage === "cloudinary" ? "Cloudinary Cloud" : (fr.filename || "Khung hiện tại");
    uploadFileName.textContent = `Đang dùng ảnh hiện tại (${srcLabel}) — bấm nếu muốn đổi PNG khác`;
    pngFileInput.value = "";
    renderStage();
    renderSavedFrames();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  // ---------- Save Frame to Backend ----------
  btnSaveFrame.addEventListener("click", async () => {
    const name = frameNameInput.value.trim();
    if (!name) {
      showToast("⚠️ Vui lòng nhập tên mẫu khung!");
      frameNameInput.focus();
      return;
    }
    if (!state.editingFrameId && !state.uploadedFile) {
      showToast("⚠️ Vui lòng tải lên file khung PNG trong suốt!");
      return;
    }
    if (!state.slots.length) {
      showToast("⚠️ Vui lòng bấm '+ Thêm ô ảnh' để đặt ít nhất 1 ô ảnh trên khung!");
      return;
    }

    const priceNum = Math.max(0, Number(framePriceInput.value) || 0);
    const fd = new FormData();
    fd.append("name", name);
    fd.append("category", frameCategorySelect.value || "daily");
    fd.append("bg_color", state.bgColor);
    fd.append("slots", JSON.stringify(state.slots));
    fd.append("price", String(priceNum));
    fd.append("is_premium", priceNum > 0 ? "true" : "false");
    fd.append("includes_video", chkFrameIncludesVideo.checked ? "true" : "false");
    fd.append("remove_green", chkRemoveGreen.checked ? "true" : "false");
    if (state.uploadedFile) {
      fd.append("file", state.uploadedFile);
    }

    const isEdit = Boolean(state.editingFrameId);
    const url = isEdit ? `/api/frames/${encodeURIComponent(state.editingFrameId)}` : "/api/frames";
    const method = isEdit ? "PUT" : "POST";

    if (frameUploadInFlight) return;
    setFrameUploadControlsLocked(true, "Đang xử lý & tải khung lên Cloudinary, vui lòng đợi...");
    chromaStatusNote.className = "chroma-status-note is-loading";
    chromaStatusNote.replaceChildren();
    const saveSp = document.createElement("span");
    saveSp.className = "admin-inline-spinner";
    saveSp.setAttribute("aria-hidden", "true");
    chromaStatusNote.append(
      saveSp,
      document.createTextNode(" Đang xử lý & tải khung lên Cloudinary, vui lòng đợi...")
    );

    try {
      const res = await adminFetchWithTimeout(
        url,
        { method, body: fd },
        ADMIN_FRAME_UPLOAD_TIMEOUT_MS
      );
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể lưu khung");

      chromaStatusNote.className = "chroma-status-note success";
      chromaStatusNote.textContent = isEdit
        ? "✅ Đã cập nhật mẫu khung & đồng bộ lên Cloudinary thành công!"
        : "✅ Đã lưu mẫu khung mới lên Cloudinary & PostgreSQL thành công!";
      showToast(isEdit ? "✅ Đã cập nhật mẫu khung thành công!" : "✅ Đã lưu mẫu khung mới thành công!");
      await fetchFrames();
      if (data.frame) {
        loadFrameIntoEditor(data.frame);
      }
    } catch (err) {
      const isTimeout = err && (String(err.message || "").includes("timeout_") || err.name === "AbortError");
      const msg = isTimeout
        ? "Quá thời gian tải khung (60 giây) — vui lòng kiểm tra mạng và thử lại."
        : (err && err.message) || "Không thể lưu khung";
      chromaStatusNote.className = "chroma-status-note";
      chromaStatusNote.textContent = "⚠️ " + msg;
      showToast("❌ Lỗi: " + msg);
    } finally {
      setFrameUploadControlsLocked(
        false,
        state.editingFrameId ? "💾 CẬP NHẬT KHUNG ẢNH" : "💾 LƯU KHUNG ẢNH MỚI"
      );
    }
  });

  // ---------- Saved Frames List ----------
  function updateFramesPricingNote() {
    if (!framesPricingStatusNote) return;
    if (state.pricingEnabled) {
      framesPricingStatusNote.textContent = "💳 Đang bật Thu phí — áp dụng giá riêng của từng khung";
      framesPricingStatusNote.classList.remove("ready");
    } else {
      framesPricingStatusNote.textContent = "🟢 Đang ở chế độ Miễn phí — tất cả khung tạm tính 0đ";
      framesPricingStatusNote.classList.add("ready");
    }
  }

  async function fetchFrames() {
    const seqAtStart = switchMutationSeq;
    try {
      const res = await adminFetchWithTimeout(`/api/frames?_t=${Date.now()}`, {}, 15000);
      if (!res.ok) return;
      const data = await res.json();
      state.frames = data.frames || [];
      if (
        seqAtStart === switchMutationSeq &&
        !switchUpdateInFlight &&
        (data.pricing_enabled !== undefined || data.paid_mode !== undefined)
      ) {
        applyMasterSwitchesUI({
          pricing_enabled: data.pricing_enabled !== undefined ? data.pricing_enabled : data.paid_mode,
          free_watermark_enabled: data.free_watermark_enabled,
        });
      } else {
        updateFramesPricingNote();
      }
      renderSavedFrames();
    } catch (e) {
      console.error(e);
    }
  }

  function safeUrl(u) {
    if (typeof u !== "string") return "";
    if (u.startsWith("/") || u.startsWith("https://") || u.startsWith("http://") || u.startsWith("blob:")) {
      return u;
    }
    return "";
  }

  adminFrameCategoryTabs.querySelectorAll(".cat-pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.adminCategoryFilter = btn.getAttribute("data-cat") || "all";
      adminFrameCategoryTabs.querySelectorAll(".cat-pill-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderSavedFrames();
    });
  });

  function renderSavedFrames() {
    const counts = { all: state.frames.length, daily: 0, christmas: 0, tet: 0, mid_autumn: 0 };
    state.frames.forEach((f) => {
      const c = f.category || "daily";
      if (counts[c] !== undefined) counts[c] += 1;
    });
    adminFrameCategoryTabs.querySelectorAll(".cat-pill-btn").forEach((btn) => {
      const cat = btn.getAttribute("data-cat") || "all";
      const label = cat === "all" ? "Tất cả" : (CATEGORY_LABELS[cat] || cat);
      btn.textContent = `${label} (${counts[cat] || 0})`;
    });

    const filtered =
      state.adminCategoryFilter === "all"
        ? state.frames
        : state.frames.filter((f) => (f.category || "daily") === state.adminCategoryFilter);

    savedFramesCount.textContent =
      state.adminCategoryFilter === "all"
        ? `${state.frames.length} khung`
        : `${filtered.length} / ${state.frames.length} khung`;

    savedFramesGrid.replaceChildren();
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.style.gridColumn = "1 / -1";
      const strong = document.createElement("strong");
      strong.textContent = "Chưa có khung nào trong nhóm này";
      empty.appendChild(strong);
      savedFramesGrid.appendChild(empty);
      return;
    }

    filtered.forEach((fr) => {
      const isEditing = fr.id === state.editingFrameId;
      const badge = fr.storage === "cloudinary" ? "☁️ Cloud" : (fr.is_default ? "⭐ Mẫu" : "💾 Local");
      const catId = fr.category || "daily";
      const catLabel = CATEGORY_LABELS[catId] || "Ngày thường";

      const card = document.createElement("div");
      card.className = "saved-frame-card" + (isEditing ? " editing" : "");

      const wrap = document.createElement("div");
      wrap.className = "frame-thumb-wrap";
      const img = document.createElement("img");
      img.src = safeUrl(fr.image_url);
      img.alt = fr.name || "";
      img.loading = "lazy";
      wrap.appendChild(img);

      const badgesRow = document.createElement("div");
      badgesRow.className = "saved-frame-badges";

      const catBadge = document.createElement("span");
      catBadge.className = `frame-cat-badge cat-${catId}`;
      catBadge.textContent = catLabel;

      const isStrip = fr.format_type === "strip_2x6" || Number(fr.width || 1200) <= 700;
      const sizeBadge = document.createElement("span");
      sizeBadge.className = "frame-size-badge" + (isStrip ? " is-strip" : "");
      sizeBadge.textContent = isStrip ? "600×1800" : "1200×1800";

      badgesRow.append(catBadge, sizeBadge);

      const title = document.createElement("div");
      title.className = "frame-card-title";
      title.textContent = fr.name || "";

      const sub = document.createElement("div");
      sub.className = "frame-card-sub";
      const origPrice = Math.max(0, Number(fr.price || 0));
      const priceLabel = !state.pricingEnabled
        ? (origPrice > 0 ? `0đ (giá gốc ${origPrice.toLocaleString("vi-VN")}đ)` : "0đ (Free)")
        : (origPrice > 0 ? `${origPrice.toLocaleString("vi-VN")}đ` : "0đ (Free)");
      const slotCnt = (fr.slots || []).length || Number(fr.slot_count || 0);
      const vidLabel = fr.includes_video ? " • +MP4" : "";
      sub.textContent = `Áp dụng cho gói ${slotCnt} ảnh • ${priceLabel}${vidLabel} • ${badge}`;

      const priceRow = document.createElement("div");
      priceRow.className = "frame-price-quick-row";
      const priceInp = document.createElement("input");
      priceInp.type = "number";
      priceInp.min = "0";
      priceInp.step = "1000";
      priceInp.className = "frame-price-quick-input";
      priceInp.value = String(origPrice);
      priceInp.title = "Giá gốc khung (VNĐ, giữ nguyên khi bật/tắt Paid Mode)";
      const priceSaveBtn = document.createElement("button");
      priceSaveBtn.type = "button";
      priceSaveBtn.className = "btn btn-sm frame-price-quick-btn";
      priceSaveBtn.textContent = "💾 Lưu giá";
      priceSaveBtn.addEventListener("click", async () => {
        const newPrice = Math.max(0, Math.round(Number(priceInp.value) || 0));
        priceSaveBtn.disabled = true;
        try {
          const res = await fetch(`/api/frames/${encodeURIComponent(fr.id)}/price`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ price: newPrice }),
          });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Không thể cập nhật giá khung");
          showToast(`💰 Đã lưu giá "${fr.name}": ${newPrice.toLocaleString("vi-VN")}đ!`);
          await fetchFrames();
        } catch (err) {
          showToast("❌ " + err.message);
        } finally {
          priceSaveBtn.disabled = false;
        }
      });
      priceRow.append(priceInp, priceSaveBtn);

      const catSel = document.createElement("select");
      catSel.className = "frame-cat-quick-select";
      catSel.title = "Đổi nhanh chủ đề khung";
      Object.entries(CATEGORY_LABELS).forEach(([cid, clabel]) => {
        const opt = document.createElement("option");
        opt.value = cid;
        opt.textContent = `Chủ đề: ${clabel}`;
        if (cid === catId) opt.selected = true;
        catSel.appendChild(opt);
      });
      catSel.addEventListener("change", async () => {
        const newCat = catSel.value;
        catSel.disabled = true;
        try {
          const res = await fetch(`/api/frames/${encodeURIComponent(fr.id)}/category`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ category: newCat }),
          });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Không thể đổi chủ đề");
          showToast(`🏷️ Đã chuyển "${fr.name}" sang nhóm ${CATEGORY_LABELS[newCat] || newCat}!`);
          await fetchFrames();
        } catch (err) {
          showToast("❌ " + err.message);
          catSel.value = catId;
        } finally {
          catSel.disabled = false;
        }
      });

      const actions = document.createElement("div");
      actions.className = "saved-frame-actions";

      const editBtn = document.createElement("button");
      editBtn.className = "btn btn-sm";
      editBtn.type = "button";
      editBtn.textContent = "✏️ Sửa";
      editBtn.addEventListener("click", () => loadFrameIntoEditor(fr));

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-danger";
      delBtn.type = "button";
      delBtn.textContent = "🗑️ Xóa";
      delBtn.addEventListener("click", async () => {
        if (!confirm(`Bạn có chắc muốn xóa mẫu khung "${fr.name}"?`)) return;
        try {
          const res = await fetch(`/api/frames/${encodeURIComponent(fr.id)}`, { method: "DELETE" });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Xóa thất bại");
          if (state.editingFrameId === fr.id) resetEditorToNew();
          showToast("🗑️ Đã xóa mẫu khung!");
          await fetchFrames();
        } catch (err) {
          showToast("❌ " + err.message);
        }
      });

      actions.append(editBtn, delBtn);
      card.append(wrap, badgesRow, title, sub, priceRow, catSel, actions);
      savedFramesGrid.appendChild(card);
    });
  }

  // ---------- Mock Camera & Sessions Management ----------
  async function triggerMockShoot() {
    btnMockShootTop.disabled = true;
    btnMockShootPanel.disabled = true;
    try {
      const res = await fetch("/api/mock-shoot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_count: 6 }),
      });
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tạo ảnh test");
      showToast(`📸 Đã tạo lượt chụp test "${data.session_id}" (${data.photo_count} ảnh)!`);
      await fetchSessions();
    } catch (err) {
      showToast("❌ " + err.message);
    } finally {
      btnMockShootTop.disabled = false;
      btnMockShootPanel.disabled = false;
    }
  }

  btnMockShootTop.addEventListener("click", triggerMockShoot);
  btnMockShootPanel.addEventListener("click", triggerMockShoot);
  btnRefreshSessionsAdmin.addEventListener("click", async () => {
    await fetchSessions();
    showToast("🔄 Đã quét lại hot_folder!");
  });

  async function fetchSessions() {
    try {
      const res = await fetch("/api/sessions");
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      state.sessions = data.sessions || [];
      if (data.hot_folder) {
        hotFolderPathText.textContent = data.hot_folder;
      }
      renderAdminSessions();
    } catch (e) {
      console.error(e);
    }
  }

  function renderAdminSessions() {
    adminSessionList.replaceChildren();
    if (!state.sessions.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const strong = document.createElement("strong");
      strong.textContent = "Chưa có lượt chụp nào trong hot_folder";
      empty.appendChild(strong);
      empty.appendChild(document.createTextNode('Bấm nút "📷 Chụp giả lập / Tạo ảnh test" ở trên để tạo ngay 1 bộ ảnh mẫu!'));
      adminSessionList.appendChild(empty);
      return;
    }

    state.sessions.forEach((s) => {
      const firstThumb = s.photos[0] ? safeUrl(s.photos[0].thumb_url) : "";
      const row = document.createElement("div");
      row.className = "session-manage-row";

      const left = document.createElement("div");
      left.className = "session-manage-left";
      if (firstThumb) {
        const img = document.createElement("img");
        img.className = "session-mini-thumb";
        img.src = firstThumb;
        img.alt = "";
        left.appendChild(img);
      }

      const infoDiv = document.createElement("div");
      const nameDiv = document.createElement("div");
      nameDiv.style.fontWeight = "800";
      nameDiv.style.fontSize = "15px";
      nameDiv.textContent = s.name || "";

      const metaDiv = document.createElement("div");
      metaDiv.style.fontSize = "12.5px";
      metaDiv.style.color = "var(--text-muted)";
      metaDiv.style.marginTop = "3px";
      metaDiv.textContent = `🖼️ ${s.photo_count} ảnh • 🕒 ${s.updated_label || ""}`;

      infoDiv.append(nameDiv, metaDiv);
      left.appendChild(infoDiv);

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-danger";
      delBtn.type = "button";
      delBtn.textContent = "🗑️ Xóa phiên";
      delBtn.addEventListener("click", async () => {
        if (!confirm(`Xóa lượt chụp "${s.id}" khỏi hot_folder?`)) return;
        try {
          const res = await fetch(`/api/sessions/${encodeURIComponent(s.id)}`, { method: "DELETE" });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Không thể xóa phiên");
          showToast("🗑️ Đã xóa lượt chụp!");
          await fetchSessions();
        } catch (err) {
          showToast("❌ " + err.message);
        }
      });

      row.append(left, delBtn);
      adminSessionList.appendChild(row);
    });
  }

  // ---------- Settings ----------
  async function fetchInfoAndSettings() {
    try {
      const res = await fetch("/api/info");
      const data = await res.json();
      lanAutoUrl.textContent = data.auto_base_url || "http://localhost:8000";
      hotFolderPathText.textContent = data.hot_folder || "";
      if (data.settings) {
        settingStudioName.value = data.settings.studio_name || "PHOTOBOOTH STUDIO";
        settingPublicUrl.value = data.settings.public_base_url || "";
      }
    } catch (e) {
      console.error(e);
    }
  }

  btnSaveSettings.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          studio_name: settingStudioName.value.trim() || "PHOTOBOOTH STUDIO",
          public_base_url: settingPublicUrl.value.trim(),
        }),
      });
      if (handleAdminAuthError(res.status)) return;
      if (!res.ok) throw new Error("Không thể lưu cài đặt");
      showToast("✅ Đã lưu cài đặt Studio & QR!");
      await fetchInfoAndSettings();
    } catch (err) {
      showToast("❌ " + err.message);
    }
  });

  // ---------- Camera Tether Mode & 3 Master Switches (Admin Only) ----------
  let switchUpdateInFlight = false;
  let switchMutationSeq = 0;
  const confirmingCashIds = new Set();
  let tetherPollInFlight = false;

  function applyMasterSwitchesUI(partial = {}, rerenderFramesIfChanged = false) {
    if (!partial || typeof partial !== "object") return;

    const prevPricing = state.switches.pricing_enabled;
    const tetherOn =
      partial.camera_tether_mode !== undefined
        ? parseStrictBool(partial.camera_tether_mode, state.switches.camera_tether_mode)
        : state.switches.camera_tether_mode;
    const rawPricing =
      partial.pricing_enabled !== undefined
        ? partial.pricing_enabled
        : partial.paid_mode !== undefined
          ? partial.paid_mode
          : undefined;
    const pricingOn =
      rawPricing !== undefined
        ? parseStrictBool(rawPricing, state.switches.pricing_enabled)
        : state.switches.pricing_enabled;
    const wmOn =
      partial.free_watermark_enabled !== undefined
        ? parseStrictBool(partial.free_watermark_enabled, state.switches.free_watermark_enabled)
        : state.switches.free_watermark_enabled;

    state.switches.camera_tether_mode = tetherOn;
    state.switches.pricing_enabled = pricingOn;
    state.switches.free_watermark_enabled = wmOn;
    state.pricingEnabled = pricingOn;

    // 1. Camera Tether Mode — single boolean source of truth
    if (chkTetherMode) chkTetherMode.checked = tetherOn;
    if (cardSwitchTether) cardSwitchTether.classList.toggle("on", tetherOn);
    if (tetherSwitchStatusText) {
      tetherSwitchStatusText.textContent = tetherOn
        ? "🟢 BẬT — Sẵn sàng nhận ảnh từ máy ảnh"
        : "⚪ TẮT — watcher.py đang nằm chờ";
    }
    if (tetherHeroBox) tetherHeroBox.classList.toggle("active", tetherOn);
    if (tetherSwitchLabel) tetherSwitchLabel.textContent = tetherOn ? "🟢 ĐANG BẬT" : "⚪ TẮT";
    if (tetherModeHeadline) {
      tetherModeHeadline.textContent = tetherOn
        ? "🟢 Chế độ chụp bằng máy ảnh đang BẬT — Sẵn sàng nhận ảnh DSLR"
        : "Chế độ chụp bằng máy ảnh đang TẮT";
    }

    // 2. Paid Mode (pricing_enabled) — single boolean source of truth for checkbox + badge + banner + notes
    if (chkPricingEnabled) chkPricingEnabled.checked = pricingOn;
    if (cardSwitchPricing) {
      cardSwitchPricing.classList.toggle("on", pricingOn);
      cardSwitchPricing.classList.toggle("warn-off", !pricingOn);
    }
    if (pricingSwitchStatusText) {
      pricingSwitchStatusText.textContent = pricingOn
        ? "🟢 BẬT — Thu phí theo giá khung"
        : "🟡 TẮT — Miễn phí toàn bộ (FREE 0đ)";
    }
    if (freeModeWarningBanner) {
      freeModeWarningBanner.classList.toggle("hidden", pricingOn);
    }

    // 3. Free Watermark — single boolean source of truth
    if (chkFreeWatermark) chkFreeWatermark.checked = wmOn;
    if (cardSwitchWatermark) cardSwitchWatermark.classList.toggle("on", wmOn);
    if (watermarkSwitchStatusText) {
      watermarkSwitchStatusText.textContent = wmOn
        ? "🟢 BẬT — Gắn watermark lên ảnh khung miễn phí"
        : "⚪ TẮT — Ảnh miễn phí xuất sạch hoàn toàn";
    }

    updateFramesPricingNote();
    if (packagesPricingStatusNote) {
      packagesPricingStatusNote.textContent = pricingOn
        ? "🟢 Paid Mode đang BẬT — Trang khách và mã VietQR tính tiền theo đúng giá trong bảng dưới theo thời gian thực. Sửa xong bấm Lưu thay đổi là áp dụng ngay."
        : "⚠️ Paid Mode đang TẮT (FREE toàn bộ) — Trang khách hiển thị FREE (0đ), nhưng giá gốc bạn chỉnh bên dưới vẫn được lưu nguyên trong Database.";
    }
    if (rerenderFramesIfChanged && prevPricing !== pricingOn && state.frames.length) {
      renderSavedFrames();
    }
  }

  function populateTetherFrameSelect(selectedId) {
    const prev = selectedId !== undefined ? selectedId : tetherFrameSelect.value;
    tetherFrameSelect.replaceChildren();
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "-- Không tự ghép khung (chỉ nhận ảnh + MP4) --";
    tetherFrameSelect.appendChild(noneOpt);
    state.frames.forEach((fr) => {
      const opt = document.createElement("option");
      opt.value = fr.id;
      opt.textContent = `${fr.name} (${(fr.slots || []).length} ô)`;
      tetherFrameSelect.appendChild(opt);
    });
    if (prev && state.frames.some((f) => f.id === prev)) {
      tetherFrameSelect.value = prev;
    }
  }

  function renderTetherSnapshot(data) {
    if (!data) return;

    // Bind ALL 3 master switches & badges strictly from the same boolean variables
    applyMasterSwitchesUI(data, true);

    if (data.active_frame_id !== undefined) {
      populateTetherFrameSelect(data.active_frame_id || "");
    }

    const on = state.switches.camera_tether_mode;
    if (data.watcher_connected !== undefined) {
      if (data.watcher_connected) {
        tetherWatcherPill.textContent = `🟢 Laptop watcher.py đã kết nối (${data.watcher_last_seen_seconds}s trước)`;
        tetherWatcherPill.classList.add("ready");
        tetherConnVal.textContent = on ? "🟢 Đang kết nối máy ảnh" : "🟡 Watcher sẵn sàng (Tether TẮT)";
      } else {
        tetherWatcherPill.textContent = "⚪ Đang chờ watcher.py trên laptop...";
        tetherWatcherPill.classList.remove("ready");
        tetherConnVal.textContent = on ? "🟡 Chờ watcher.py kết nối" : "⚪ Đang tắt";
      }
    }

    if (data.tether_photo_limit !== undefined) {
      tetherLimitInput.value = String(data.tether_photo_limit || 6);
    }
    if (data.tether_token !== undefined) {
      tetherTokenInput.value = data.tether_token || "";
      btnRotateTetherToken.disabled = Boolean(data.tether_token_from_env);
      watcherCmdHint.textContent = `python watcher.py --server ${data.server_base_url || window.location.origin} --token <TETHER_TOKEN>`;
    }

    if (!("active_session" in data)) return;

    const sess = data.active_session;
    tetherPhotosGrid.replaceChildren();
    if (!sess) {
      tetherActiveIdLabel.textContent = "chưa có lượt";
      tetherPhotoProgress.textContent = `0 / ${data.tether_photo_limit || 6} ảnh`;
      tetherVideoStatus.textContent = "⏳ Chưa tạo lượt";
      tetherQrSessionTitle.textContent = "Bật Tether Mode hoặc bấm 'Tạo lượt chụp mới'";
      tetherQrBox.classList.add("hidden");
      tetherQrUrl.classList.add("hidden");
      btnOpenTetherAlbum.classList.add("hidden");
      tetherVideoPreviewWrap.classList.add("hidden");
      return;
    }

    tetherActiveIdLabel.textContent = sess.id;
    tetherPhotoProgress.textContent = `${sess.photo_count || 0} / ${sess.photo_limit || 6} ảnh`;
    tetherVideoStatus.textContent = sess.has_video ? "✅ Video MP4 đã sẵn sàng" : `⏳ Chờ đủ ${sess.photo_limit || 6} ảnh`;
    tetherQrSessionTitle.textContent = sess.label || sess.id;

    if (sess.qr_data_uri) {
      tetherQrImg.src = sess.qr_data_uri;
      tetherQrUrl.textContent = sess.qr_url || "";
      btnOpenTetherAlbum.href = safeUrl(sess.qr_url || "");
      tetherQrBox.classList.remove("hidden");
      tetherQrUrl.classList.remove("hidden");
      btnOpenTetherAlbum.classList.remove("hidden");
    }

    (sess.photos || []).forEach((p) => {
      const img = document.createElement("img");
      img.src = safeUrl(p.admin_thumb_url || p.url);
      img.alt = p.filename || "";
      img.loading = "lazy";
      tetherPhotosGrid.appendChild(img);
    });

    if (sess.has_video && sess.video_url) {
      if (tetherAdminVideo.getAttribute("data-src") !== sess.video_url) {
        tetherAdminVideo.setAttribute("data-src", sess.video_url);
        tetherAdminVideo.src = safeUrl(sess.video_url);
      }
      tetherVideoPreviewWrap.classList.remove("hidden");
    } else {
      tetherVideoPreviewWrap.classList.add("hidden");
    }
  }

  async function fetchTetherStatus() {
    if (tetherPollInFlight || switchUpdateInFlight) return "skipped";
    tetherPollInFlight = true;
    const seqAtStart = switchMutationSeq;
    try {
      const res = await adminFetchWithTimeout(`/api/admin/tether?_t=${Date.now()}`, {}, 12000);
      if (handleAdminAuthError(res.status)) return "auth_error";
      if (!res.ok) {
        return res.status >= 500 || res.status === 429 ? "transient_error" : "error";
      }
      const data = await res.json();
      // Never overwrite a newer user switch toggle with an older in-flight poll response
      if (seqAtStart !== switchMutationSeq || switchUpdateInFlight) return "ok";
      renderTetherSnapshot(data);
      return "ok";
    } catch (e) {
      if (!e || e.name !== "AbortError") console.error(e);
      return "transient_error";
    } finally {
      tetherPollInFlight = false;
    }
  }

  function setSwitchesLocked(locked, activeCard = null) {
    if (chkTetherMode) chkTetherMode.disabled = locked;
    if (chkPricingEnabled) chkPricingEnabled.disabled = locked;
    if (chkFreeWatermark) chkFreeWatermark.disabled = locked;
    if (btnQuickReenablePricing) btnQuickReenablePricing.disabled = locked;
    [cardSwitchTether, cardSwitchPricing, cardSwitchWatermark].forEach((c) => {
      if (c) c.classList.toggle("saving", Boolean(locked && c === activeCard));
    });
  }

  async function updateAdminSwitch(payload, successMsg, activeCard = null) {
    if (switchUpdateInFlight) return;
    const prevSwitches = { ...state.switches };
    switchUpdateInFlight = true;
    switchMutationSeq += 1;

    // Immediately keep checkbox & badge 100% synchronized during save
    applyMasterSwitchesUI(payload, false);
    setSwitchesLocked(true, activeCard);

    try {
      const res = await adminFetchWithTimeout(
        "/api/admin/switches",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        },
        15000
      );

      if (res.status === 401 || res.status === 403) {
        applyMasterSwitchesUI(prevSwitches, false);
        handleAdminAuthError(res.status);
        return;
      }

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: ${data.detail || "Không thể lưu cài đặt trên máy chủ"}`);
      }

      // Apply authoritative booleans returned straight from PostgreSQL
      renderTetherSnapshot(data);
      showToast(successMsg);

      // Refresh frames/packages asynchronously so switch NEVER blocks on heavy DOM updates
      fetchFrames();
      fetchPackages();
    } catch (err) {
      // Rollback toggle & badge immediately to previous state on ANY error/timeout, with explicit HTTP error toast
      applyMasterSwitchesUI(prevSwitches, false);
      const errMsg =
        err && err.name === "AbortError"
          ? "Quá thời gian chờ (15s) — đã hoàn tác công tắc, vui lòng thử lại!"
          : (err && err.message) || "Không thể cập nhật cài đặt";
      showToast("❌ Lỗi cập nhật công tắc (" + errMsg + ")");
    } finally {
      switchUpdateInFlight = false;
      setSwitchesLocked(false, null);
    }
  }

  chkPricingEnabled.addEventListener("change", () => {
    const enabled = Boolean(chkPricingEnabled.checked);
    updateAdminSwitch(
      { pricing_enabled: enabled },
      enabled ? "💳 Đã BẬT chế độ thu phí khung hình (VietQR)!" : "🎁 Đã TẮT thu phí — Mở FREE toàn bộ khung!",
      cardSwitchPricing
    );
  });

  btnQuickReenablePricing.addEventListener("click", (e) => {
    e.preventDefault();
    updateAdminSwitch(
      { pricing_enabled: true },
      "💳 Đã BẬT lại chế độ thu phí khung hình (VietQR)!",
      cardSwitchPricing
    );
  });

  chkFreeWatermark.addEventListener("change", () => {
    const enabled = Boolean(chkFreeWatermark.checked);
    updateAdminSwitch(
      { free_watermark_enabled: enabled },
      enabled ? "🏷️ Đã BẬT gắn watermark cho ảnh miễn phí!" : "✨ Đã TẮT watermark — Ảnh miễn phí sẽ xuất sạch hoàn toàn!",
      cardSwitchWatermark
    );
  });

  tetherFrameSelect.addEventListener("change", async () => {
    const fid = tetherFrameSelect.value;
    const fr = state.frames.find((x) => x.id === fid);
    if (fr && fr.slots && fr.slots.length) {
      tetherLimitInput.value = String(fr.slots.length);
    }
    if (chkTetherMode.checked) {
      try {
        const res = await adminFetchWithTimeout(
          "/api/admin/tether-mode",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              enabled: true,
              frame_id: fid,
              photo_limit: Number(tetherLimitInput.value) || 6,
            }),
          },
          15000
        );
        if (handleAdminAuthError(res.status)) return;
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = await res.json();
        renderTetherSnapshot(d);
        showToast("🖼️ Đã cập nhật khung hình cho Chế độ Máy ảnh!");
      } catch (err) {
        showToast("❌ Không thể cập nhật khung máy ảnh: " + ((err && err.message) || "Lỗi mạng"));
      }
    }
  });

  chkTetherMode.addEventListener("change", () => {
    const enabled = Boolean(chkTetherMode.checked);
    updateAdminSwitch(
      { camera_tether_mode: enabled },
      enabled ? "🟢 Đã BẬT Chế độ chụp bằng máy ảnh!" : "⚪ Đã TẮT Chế độ chụp bằng máy ảnh.",
      cardSwitchTether
    );
  });

  btnNewTetherSession.addEventListener("click", async () => {
    btnNewTetherSession.disabled = true;
    try {
      const res = await fetch("/api/admin/tether/new-session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          label: tetherLabelInput.value.trim(),
          photo_limit: Number(tetherLimitInput.value) || 6,
          frame_id: tetherFrameSelect.value || "",
        }),
      });
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tạo lượt mới");
      tetherLabelInput.value = "";
      renderTetherSnapshot(data);
      await fetchSessions();
      showToast("📸 Đã tạo lượt chụp mới & sinh mã QR Album!");
    } catch (err) {
      showToast("❌ " + err.message);
    } finally {
      btnNewTetherSession.disabled = false;
    }
  });

  btnToggleTokenVis.addEventListener("click", () => {
    const hidden = tetherTokenInput.type === "password";
    tetherTokenInput.type = hidden ? "text" : "password";
    btnToggleTokenVis.textContent = hidden ? "🙈 Ẩn" : "👁️ Hiện";
  });

  btnCopyTetherToken.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(tetherTokenInput.value);
      showToast("📋 Đã copy Tether API Token!");
    } catch (_) {
      tetherTokenInput.type = "text";
      tetherTokenInput.select();
      document.execCommand("copy");
      showToast("📋 Đã copy Tether API Token!");
    }
  });

  btnRotateTetherToken.addEventListener("click", async () => {
    if (!confirm("Tạo mã Tether Token mới? Bạn sẽ cần cập nhật lại token cho watcher.py trên laptop.")) return;
    try {
      const res = await fetch("/api/admin/tether/rotate-token", { method: "POST" });
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      renderTetherSnapshot(data);
      showToast("🔄 Đã tạo Tether Token mới!");
    } catch (err) {
      showToast("❌ " + err.message);
    }
  });

  // ---------- Shoot Packages & Print Packages Manager (Inline Edit + Add + Delete) ----------
  function formatMMSS(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  async function fetchPackages() {
    const seqAtStart = switchMutationSeq;
    try {
      const ts = Date.now();
      const [resShoot, resPrint] = await Promise.all([
        adminFetchWithTimeout(`/api/admin/packages?_t=${ts}`, {}, 15000),
        adminFetchWithTimeout(`/api/admin/print-packages?_t=${ts}`, {}, 15000),
      ]);
      if (handleAdminAuthError(resShoot.status) || handleAdminAuthError(resPrint.status)) return;
      if (resShoot.ok) {
        const data = await resShoot.json();
        state.packages = data.packages || [];
        if (
          seqAtStart === switchMutationSeq &&
          !switchUpdateInFlight &&
          (data.pricing_enabled !== undefined || data.paid_mode !== undefined)
        ) {
          applyMasterSwitchesUI({
            pricing_enabled: data.pricing_enabled !== undefined ? data.pricing_enabled : data.paid_mode,
          });
        }
      }
      if (resPrint.ok) {
        const pdata = await resPrint.json();
        state.printPackages = pdata.print_packages || [];
      }
      renderAdminPackages();
      renderAdminPrintPackages();
    } catch (e) {
      if (!e || e.name !== "AbortError") console.error(e);
    }
  }

  function renderAdminPackages() {
    const activeCnt = state.packages.filter((p) => p.is_active).length;
    adminPackagesCount.textContent = `${activeCnt}/${state.packages.length} gói đang bật`;
    if (state.pricingEnabled) {
      packagesPricingStatusNote.textContent =
        "🟢 Paid Mode đang BẬT — Trang khách và mã VietQR tính tiền theo đúng giá trong bảng dưới theo thời gian thực. Sửa xong bấm Lưu thay đổi là áp dụng ngay.";
    } else {
      packagesPricingStatusNote.textContent =
        "⚠️ Paid Mode đang TẮT (FREE toàn bộ) — Trang khách hiển thị FREE (0đ), nhưng giá gốc bạn chỉnh bên dưới vẫn được lưu nguyên trong Database.";
    }

    adminPackagesTableBody.replaceChildren();
    if (!state.packages.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 7;
      td.style.textAlign = "center";
      td.style.padding = "20px";
      td.textContent = 'Chưa có gói chụp nào. Bấm "+ Thêm gói chụp mới" hoặc "Khôi phục mặc định".';
      tr.appendChild(td);
      adminPackagesTableBody.appendChild(tr);
      return;
    }

    state.packages.forEach((pkg) => {
      const tr = document.createElement("tr");
      if (!pkg.is_active) tr.classList.add("pkg-row-hidden");

      // Col 1: Name + Description
      const tdName = document.createElement("td");
      tdName.setAttribute("data-label", "Tên gói & Mô tả");
      const nameInp = document.createElement("input");
      nameInp.className = "form-input pkg-inp-name";
      nameInp.type = "text";
      nameInp.value = pkg.name || "";
      const descInp = document.createElement("input");
      descInp.className = "form-input pkg-inp-desc";
      descInp.type = "text";
      descInp.value = pkg.description || "";
      descInp.placeholder = "Mô tả gợi ý số người...";
      tdName.append(nameInp, descInp);

      // Col 2: Price
      const tdPrice = document.createElement("td");
      tdPrice.setAttribute("data-label", "Giá tiền (VNĐ)");
      const priceInp = document.createElement("input");
      priceInp.className = "form-input pkg-inp-num";
      priceInp.type = "number";
      priceInp.min = "0";
      priceInp.step = "1000";
      priceInp.value = String(pkg.price || 0);
      const priceHint = document.createElement("div");
      priceHint.className = "pkg-cell-hint";
      priceHint.textContent = state.pricingEnabled
        ? `${Number(pkg.price || 0).toLocaleString("vi-VN")}đ`
        : `FREE (Gốc: ${Number(pkg.price || 0).toLocaleString("vi-VN")}đ)`;
      priceInp.addEventListener("input", () => {
        const v = Math.max(0, Number(priceInp.value) || 0);
        priceHint.textContent = state.pricingEnabled
          ? `${v.toLocaleString("vi-VN")}đ`
          : `FREE (Gốc: ${v.toLocaleString("vi-VN")}đ)`;
      });
      tdPrice.append(priceInp, priceHint);

      // Col 3: Shot count
      const tdShots = document.createElement("td");
      tdShots.setAttribute("data-label", "Số ảnh");
      const shotsInp = document.createElement("input");
      shotsInp.className = "form-input pkg-inp-num";
      shotsInp.type = "number";
      shotsInp.min = "1";
      shotsInp.max = "30";
      shotsInp.value = String(pkg.shot_count || pkg.shots || 4);
      const shotsHint = document.createElement("div");
      shotsHint.className = "pkg-cell-hint";
      shotsHint.textContent = `${pkg.shot_count || 4} tấm`;
      shotsInp.addEventListener("input", () => {
        shotsHint.textContent = `${Math.max(1, Number(shotsInp.value) || 1)} tấm`;
      });
      tdShots.append(shotsInp, shotsHint);

      // Col 4: Shoot duration
      const tdDur = document.createElement("td");
      tdDur.setAttribute("data-label", "Thời gian (s)");
      const durInp = document.createElement("input");
      durInp.className = "form-input pkg-inp-num";
      durInp.type = "number";
      durInp.min = "15";
      durInp.max = "1800";
      durInp.step = "5";
      durInp.value = String(pkg.shoot_duration_sec || 90);
      const durHint = document.createElement("div");
      durHint.className = "pkg-cell-hint";
      durHint.textContent = `Tổng ${formatMMSS(pkg.shoot_duration_sec || 90)}`;
      durInp.addEventListener("input", () => {
        durHint.textContent = `Tổng ${formatMMSS(durInp.value)}`;
      });
      tdDur.append(durInp, durHint);

      // Col 5: Countdown per shot
      const tdCd = document.createElement("td");
      tdCd.setAttribute("data-label", "Đếm ngược (s)");
      const cdInp = document.createElement("input");
      cdInp.className = "form-input pkg-inp-num";
      cdInp.type = "number";
      cdInp.min = "0";
      cdInp.max = "60";
      cdInp.value = String(pkg.countdown_per_shot_sec ?? 7);
      const cdHint = document.createElement("div");
      cdHint.className = "pkg-cell-hint";
      cdHint.textContent = `${pkg.countdown_per_shot_sec ?? 7}s / tấm`;
      cdInp.addEventListener("input", () => {
        cdHint.textContent = `${Math.max(0, Number(cdInp.value) || 0)}s / tấm`;
      });
      tdCd.append(cdInp, cdHint);

      // Col 6: Active Switch
      const tdActive = document.createElement("td");
      tdActive.setAttribute("data-label", "Hiển thị");
      const activeLabel = document.createElement("label");
      activeLabel.className = "pkg-active-toggle";
      const activeChk = document.createElement("input");
      activeChk.type = "checkbox";
      activeChk.className = "switch-input";
      activeChk.checked = Boolean(pkg.is_active);
      const activeTxt = document.createElement("span");
      activeTxt.textContent = pkg.is_active ? "Hiện" : "Ẩn";
      activeChk.addEventListener("change", async () => {
        activeTxt.textContent = activeChk.checked ? "Hiện" : "Ẩn";
        tr.classList.toggle("pkg-row-hidden", !activeChk.checked);
        try {
          const res = await fetch(`/api/admin/packages/${encodeURIComponent(pkg.id)}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_active: activeChk.checked }),
          });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Không thể đổi trạng thái");
          showToast(activeChk.checked ? `👁️ Đã hiện "${pkg.name}"` : `🙈 Đã ẩn "${pkg.name}"`);
          await fetchPackages();
        } catch (err) {
          showToast("❌ " + err.message);
          await fetchPackages();
        }
      });
      activeLabel.append(activeChk, activeTxt);
      tdActive.appendChild(activeLabel);

      // Col 7: Save & Delete buttons
      const tdAct = document.createElement("td");
      tdAct.setAttribute("data-label", "Thao tác");
      const actWrap = document.createElement("div");
      actWrap.className = "pkg-actions-cell";

      const saveBtn = document.createElement("button");
      saveBtn.className = "btn btn-primary btn-sm";
      saveBtn.type = "button";
      saveBtn.textContent = "💾 Lưu thay đổi";
      saveBtn.addEventListener("click", async () => {
        saveBtn.disabled = true;
        saveBtn.textContent = "⏳...";
        try {
          const res = await fetch(`/api/admin/packages/${encodeURIComponent(pkg.id)}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name: nameInp.value.trim(),
              description: descInp.value.trim(),
              price: Math.max(0, Number(priceInp.value) || 0),
              shot_count: Math.max(1, Number(shotsInp.value) || 1),
              shoot_duration_sec: Math.max(15, Number(durInp.value) || 60),
              countdown_per_shot_sec: Math.max(0, Number(cdInp.value) || 0),
              is_active: activeChk.checked,
            }),
          });
          if (handleAdminAuthError(res.status)) return;
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Không thể lưu gói");
          showToast(`✅ Đã cập nhật giá thành công ("${data.package.name}")!`);
          await fetchPackages();
        } catch (err) {
          showToast("❌ " + err.message);
        } finally {
          saveBtn.disabled = false;
          saveBtn.textContent = "💾 Lưu thay đổi";
        }
      });

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-danger btn-sm";
      delBtn.type = "button";
      delBtn.textContent = "🗑️ Xóa";
      delBtn.addEventListener("click", async () => {
        if (!confirm(`Xóa vĩnh viễn gói chụp "${pkg.name}"?`)) return;
        try {
          const res = await fetch(`/api/admin/packages/${encodeURIComponent(pkg.id)}`, { method: "DELETE" });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Xóa thất bại");
          showToast(`🗑️ Đã xóa gói "${pkg.name}"`);
          await fetchPackages();
        } catch (err) {
          showToast("❌ " + err.message);
        }
      });

      actWrap.append(saveBtn, delBtn);
      tdAct.appendChild(actWrap);

      tr.append(tdName, tdPrice, tdShots, tdDur, tdCd, tdActive, tdAct);
      adminPackagesTableBody.appendChild(tr);
    });
  }

  function renderAdminPrintPackages() {
    if (!adminPrintPackagesTableBody) return;
    const activeCnt = state.printPackages.filter((p) => p.is_active).length;
    if (adminPrintPackagesCount) {
      adminPrintPackagesCount.textContent = `${activeCnt}/${state.printPackages.length} gói in đang bật`;
    }
    adminPrintPackagesTableBody.replaceChildren();
    if (!state.printPackages.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.style.textAlign = "center";
      td.style.padding = "20px";
      td.textContent = 'Chưa có gói in nào. Bấm "+ Thêm gói in mới" hoặc "Khôi phục mặc định".';
      tr.appendChild(td);
      adminPrintPackagesTableBody.appendChild(tr);
      return;
    }

    state.printPackages.forEach((pp) => {
      const tr = document.createElement("tr");
      if (!pp.is_active) tr.classList.add("pkg-row-hidden");

      // Col 1: Name + Description
      const tdName = document.createElement("td");
      tdName.setAttribute("data-label", "Tên gói in & Mô tả");
      const nameInp = document.createElement("input");
      nameInp.className = "form-input pkg-inp-name";
      nameInp.type = "text";
      nameInp.value = pp.name || "";
      const descInp = document.createElement("input");
      descInp.className = "form-input pkg-inp-desc";
      descInp.type = "text";
      descInp.value = pp.description || "";
      descInp.placeholder = "Mô tả ngắn...";
      tdName.append(nameInp, descInp);

      // Col 2: Price
      const tdPrice = document.createElement("td");
      tdPrice.setAttribute("data-label", "Giá tiền (VNĐ)");
      const priceInp = document.createElement("input");
      priceInp.className = "form-input pkg-inp-num";
      priceInp.type = "number";
      priceInp.min = "0";
      priceInp.step = "1000";
      priceInp.value = String(pp.price || 0);
      const priceHint = document.createElement("div");
      priceHint.className = "pkg-cell-hint";
      priceHint.textContent = state.pricingEnabled
        ? `${Number(pp.price || 0).toLocaleString("vi-VN")}đ`
        : `FREE (Gốc: ${Number(pp.price || 0).toLocaleString("vi-VN")}đ)`;
      priceInp.addEventListener("input", () => {
        const v = Math.max(0, Number(priceInp.value) || 0);
        priceHint.textContent = state.pricingEnabled
          ? `${v.toLocaleString("vi-VN")}đ`
          : `FREE (Gốc: ${v.toLocaleString("vi-VN")}đ)`;
      });
      tdPrice.append(priceInp, priceHint);

      // Col 3: Copies
      const tdCopies = document.createElement("td");
      tdCopies.setAttribute("data-label", "Số bản in");
      const copiesInp = document.createElement("input");
      copiesInp.className = "form-input pkg-inp-num";
      copiesInp.type = "number";
      copiesInp.min = "1";
      copiesInp.max = "20";
      copiesInp.value = String(pp.copies || 1);
      const copiesHint = document.createElement("div");
      copiesHint.className = "pkg-cell-hint";
      copiesHint.textContent = `${pp.copies || 1} bản in`;
      copiesInp.addEventListener("input", () => {
        copiesHint.textContent = `${Math.max(1, Number(copiesInp.value) || 1)} bản in`;
      });
      tdCopies.append(copiesInp, copiesHint);

      // Col 4: Active Switch
      const tdActive = document.createElement("td");
      tdActive.setAttribute("data-label", "Hiển thị");
      const activeLabel = document.createElement("label");
      activeLabel.className = "pkg-active-toggle";
      const activeChk = document.createElement("input");
      activeChk.type = "checkbox";
      activeChk.className = "switch-input";
      activeChk.checked = Boolean(pp.is_active);
      const activeTxt = document.createElement("span");
      activeTxt.textContent = pp.is_active ? "Hiện" : "Ẩn";
      activeChk.addEventListener("change", async () => {
        activeTxt.textContent = activeChk.checked ? "Hiện" : "Ẩn";
        tr.classList.toggle("pkg-row-hidden", !activeChk.checked);
        try {
          const res = await fetch(`/api/admin/print-packages/${encodeURIComponent(pp.id)}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_active: activeChk.checked }),
          });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Không thể đổi trạng thái");
          showToast(activeChk.checked ? `👁️ Đã hiện "${pp.name}"` : `🙈 Đã ẩn "${pp.name}"`);
          await fetchPackages();
        } catch (err) {
          showToast("❌ " + err.message);
          await fetchPackages();
        }
      });
      activeLabel.append(activeChk, activeTxt);
      tdActive.appendChild(activeLabel);

      // Col 5: Save & Delete
      const tdAct = document.createElement("td");
      tdAct.setAttribute("data-label", "Thao tác");
      const actWrap = document.createElement("div");
      actWrap.className = "pkg-actions-cell";

      const saveBtn = document.createElement("button");
      saveBtn.className = "btn btn-primary btn-sm";
      saveBtn.type = "button";
      saveBtn.textContent = "💾 Lưu thay đổi";
      saveBtn.addEventListener("click", async () => {
        saveBtn.disabled = true;
        saveBtn.textContent = "⏳...";
        try {
          const res = await fetch(`/api/admin/print-packages/${encodeURIComponent(pp.id)}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name: nameInp.value.trim(),
              description: descInp.value.trim(),
              copies: Math.max(1, Number(copiesInp.value) || 1),
              price: Math.max(0, Number(priceInp.value) || 0),
              is_active: activeChk.checked,
            }),
          });
          if (handleAdminAuthError(res.status)) return;
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Không thể lưu gói in");
          showToast(`✅ Đã cập nhật giá thành công ("${data.print_package.name}")!`);
          await fetchPackages();
        } catch (err) {
          showToast("❌ " + err.message);
        } finally {
          saveBtn.disabled = false;
          saveBtn.textContent = "💾 Lưu thay đổi";
        }
      });

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-danger btn-sm";
      delBtn.type = "button";
      delBtn.textContent = "🗑️ Xóa";
      delBtn.addEventListener("click", async () => {
        if (!confirm(`Xóa vĩnh viễn gói in "${pp.name}"?`)) return;
        try {
          const res = await fetch(`/api/admin/print-packages/${encodeURIComponent(pp.id)}`, { method: "DELETE" });
          if (handleAdminAuthError(res.status)) return;
          if (!res.ok) throw new Error("Xóa thất bại");
          showToast(`🗑️ Đã xóa gói in "${pp.name}"`);
          await fetchPackages();
        } catch (err) {
          showToast("❌ " + err.message);
        }
      });

      actWrap.append(saveBtn, delBtn);
      tdAct.appendChild(actWrap);

      tr.append(tdName, tdPrice, tdCopies, tdActive, tdAct);
      adminPrintPackagesTableBody.appendChild(tr);
    });
  }

  // Add New Shoot Package Form handlers
  if (btnToggleAddPackageForm && formAddShootPackage) {
    btnToggleAddPackageForm.addEventListener("click", () => {
      formAddShootPackage.classList.toggle("hidden");
    });
  }
  if (btnCancelAddShootPackage && formAddShootPackage) {
    btnCancelAddShootPackage.addEventListener("click", () => {
      formAddShootPackage.classList.add("hidden");
    });
  }
  if (formAddShootPackage) {
    formAddShootPackage.addEventListener("submit", async (e) => {
      e.preventDefault();
      btnSubmitAddShootPackage.disabled = true;
      try {
        const res = await fetch("/api/admin/packages", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: newPkgName.value.trim(),
            price: Math.max(0, Number(newPkgPrice.value) || 0),
            shot_count: Math.max(1, Number(newPkgShots.value) || 4),
            shoot_duration_sec: Math.max(15, Number(newPkgDuration.value) || 90),
            countdown_per_shot_sec: Math.max(0, Number(newPkgCountdown.value) || 7),
            description: newPkgDesc.value.trim(),
            is_active: true,
          }),
        });
        if (handleAdminAuthError(res.status)) return;
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Không thể tạo gói chụp");
        formAddShootPackage.reset();
        formAddShootPackage.classList.add("hidden");
        showToast(`✅ Đã thêm gói chụp "${data.package.name}"!`);
        await fetchPackages();
      } catch (err) {
        showToast("❌ " + err.message);
      } finally {
        btnSubmitAddShootPackage.disabled = false;
      }
    });
  }

  // Add New Print Package Form handlers
  if (btnToggleAddPrintPackageForm && formAddPrintPackage) {
    btnToggleAddPrintPackageForm.addEventListener("click", () => {
      formAddPrintPackage.classList.toggle("hidden");
    });
  }
  if (btnCancelAddPrintPackage && formAddPrintPackage) {
    btnCancelAddPrintPackage.addEventListener("click", () => {
      formAddPrintPackage.classList.add("hidden");
    });
  }
  if (formAddPrintPackage) {
    formAddPrintPackage.addEventListener("submit", async (e) => {
      e.preventDefault();
      btnSubmitAddPrintPackage.disabled = true;
      try {
        const res = await fetch("/api/admin/print-packages", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: newPrintName.value.trim(),
            copies: Math.max(1, Number(newPrintCopies.value) || 1),
            price: Math.max(0, Number(newPrintPrice.value) || 0),
            description: newPrintDesc.value.trim(),
            is_active: true,
          }),
        });
        if (handleAdminAuthError(res.status)) return;
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Không thể tạo gói in");
        formAddPrintPackage.reset();
        formAddPrintPackage.classList.add("hidden");
        showToast(`✅ Đã thêm gói in "${data.print_package.name}"!`);
        await fetchPackages();
      } catch (err) {
        showToast("❌ " + err.message);
      } finally {
        btnSubmitAddPrintPackage.disabled = false;
      }
    });
  }

  btnResetDefaultPackages.addEventListener("click", async () => {
    if (!confirm("Khôi phục toàn bộ 6 gói chụp về giá và thời gian hẹn giờ mặc định?")) return;
    btnResetDefaultPackages.disabled = true;
    try {
      const res = await fetch("/api/admin/packages/reset-defaults", { method: "POST" });
      if (handleAdminAuthError(res.status)) return;
      if (!res.ok) throw new Error("Không thể khôi phục");
      await fetchPackages();
      showToast("↺ Đã khôi phục 6 gói chụp mặc định!");
    } catch (err) {
      showToast("❌ " + err.message);
    } finally {
      btnResetDefaultPackages.disabled = false;
    }
  });

  if (btnResetDefaultPrintPackages) {
    btnResetDefaultPrintPackages.addEventListener("click", async () => {
      if (!confirm("Khôi phục 3 gói in ảnh cứng về giá mặc định (10k / 15k / 25k)?")) return;
      btnResetDefaultPrintPackages.disabled = true;
      try {
        const res = await fetch("/api/admin/print-packages/reset-defaults", { method: "POST" });
        if (handleAdminAuthError(res.status)) return;
        if (!res.ok) throw new Error("Không thể khôi phục");
        await fetchPackages();
        showToast("↺ Đã khôi phục 3 gói in mặc định!");
      } catch (err) {
        showToast("❌ " + err.message);
      } finally {
        btnResetDefaultPrintPackages.disabled = false;
      }
    });
  }

  // ---------- Mall Booth Sessions (Create New + Cash Confirm) & Batch Print Queue ----------
  const BOOTH_STATUS_LABELS = {
    created: "Mới tạo",
    package_selected: "Chờ thanh toán",
    paid: "Đã thanh toán",
    capturing: "Đang chụp",
    capture_ended: "Đang chọn khung",
    completed: "Hoàn tất (QR 24h)",
  };

  let lastCreatedKioskUrl = "";

  async function createNewBoothSessionFromAdmin() {
    if (btnCreateBoothSessionTop) btnCreateBoothSessionTop.disabled = true;
    if (btnCreateBoothSessionPanel) btnCreateBoothSessionPanel.disabled = true;
    try {
      const res = await fetch("/api/admin/sessions/create", { method: "POST" });
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tạo phiên chụp mới");
      const tok = data.session_token || (data.session && data.session.session_token) || "";
      lastCreatedKioskUrl = data.kiosk_url || `${window.location.origin}/?booth=${encodeURIComponent(tok)}`;
      if (newBoothSessionTitle) {
        newBoothSessionTitle.textContent = `🎫 Đã tạo phiên chụp mới #${tok.slice(0, 6).toUpperCase()}`;
      }
      if (newBoothSessionSub) {
        newBoothSessionSub.textContent = `Link Kiosk chọn gói: ${lastCreatedKioskUrl}`;
      }
      if (btnOpenNewBoothKiosk) {
        btnOpenNewBoothKiosk.href = safeUrl(lastCreatedKioskUrl) || "/";
      }
      if (newBoothSessionBanner) {
        newBoothSessionBanner.classList.remove("hidden");
      }
      showToast(`🎫 Đã tạo phiên chụp mới #${tok.slice(0, 6).toUpperCase()}!`);
      await fetchBoothSessions();
    } catch (err) {
      showToast("❌ " + err.message);
    } finally {
      if (btnCreateBoothSessionTop) btnCreateBoothSessionTop.disabled = false;
      if (btnCreateBoothSessionPanel) btnCreateBoothSessionPanel.disabled = false;
    }
  }

  if (btnCreateBoothSessionTop) btnCreateBoothSessionTop.addEventListener("click", createNewBoothSessionFromAdmin);
  if (btnCreateBoothSessionPanel) btnCreateBoothSessionPanel.addEventListener("click", createNewBoothSessionFromAdmin);
  if (btnDismissBoothBanner) {
    btnDismissBoothBanner.addEventListener("click", () => newBoothSessionBanner.classList.add("hidden"));
  }
  if (btnCopyNewBoothUrl) {
    btnCopyNewBoothUrl.addEventListener("click", async () => {
      if (!lastCreatedKioskUrl) return;
      try {
        await navigator.clipboard.writeText(lastCreatedKioskUrl);
        showToast("📋 Đã copy link phiên chụp Kiosk!");
      } catch (_) {
        showToast(lastCreatedKioskUrl);
      }
    });
  }

  function updateWaitingPayBadge() {
    if (!waitingPaySessionsBadge) return;
    const sessWait = state.boothSessions.filter((s) => s.status === "package_selected").length;
    const frameWait = state.pendingFrameOrders.length;
    const totalWait = sessWait + frameWait;
    waitingPaySessionsBadge.textContent = String(totalWait);
    waitingPaySessionsBadge.classList.toggle("hidden", totalWait <= 0);
  }

  let boothSessionsPollInFlight = false;
  async function fetchBoothSessions() {
    if (!adminBoothSessionsList || boothSessionsPollInFlight) return "skipped";
    boothSessionsPollInFlight = true;
    try {
      const ts = Date.now();
      const [res, fRes] = await Promise.all([
        adminFetchWithTimeout(`/api/admin/sessions?_t=${ts}`, {}, 12000),
        adminFetchWithTimeout(`/api/admin/frame-orders?_t=${ts}`, {}, 12000),
      ]);
      if (handleAdminAuthError(res.status) || handleAdminAuthError(fRes.status)) return "auth_error";
      if (res.status >= 500 || fRes.status >= 500) return "transient_error";
      if (res.ok) {
        const data = await res.json();
        state.boothSessions = data.sessions || [];
      }
      if (fRes.ok) {
        const fData = await fRes.json();
        state.pendingFrameOrders = fData.orders || [];
      }
      updateWaitingPayBadge();
      renderBoothSessions();
      renderPendingFrameOrders();
      return "ok";
    } catch (e) {
      if (!e || e.name !== "AbortError") console.error(e);
      return "transient_error";
    } finally {
      boothSessionsPollInFlight = false;
    }
  }

  function renderPendingFrameOrders() {
    if (!adminFrameOrdersList) return;
    if (pendingFrameOrdersCount) {
      pendingFrameOrdersCount.textContent = `${state.pendingFrameOrders.length} đơn chờ`;
    }
    adminFrameOrdersList.replaceChildren();
    if (!state.pendingFrameOrders.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const strong = document.createElement("strong");
      strong.textContent = "Không có đơn mở khóa khung nào đang chờ thanh toán";
      empty.appendChild(strong);
      empty.appendChild(
        document.createTextNode("Khi khách chọn khung có phí ở Screen 7 (mã FR...), đơn sẽ hiện tại đây để Admin xác nhận tiền mặt nếu cần.")
      );
      adminFrameOrdersList.appendChild(empty);
      return;
    }

    state.pendingFrameOrders.forEach((ord) => {
      const row = document.createElement("div");
      row.className = "session-manage-row";

      const left = document.createElement("div");
      left.className = "session-manage-left";
      const info = document.createElement("div");

      const topLine = document.createElement("div");
      topLine.style.display = "flex";
      topLine.style.alignItems = "center";
      topLine.style.gap = "8px";
      topLine.style.flexWrap = "wrap";

      const codeEl = document.createElement("span");
      codeEl.className = "print-code-badge";
      codeEl.textContent = ord.order_code;

      const amtBadge = document.createElement("span");
      amtBadge.className = "status-badge pending";
      amtBadge.textContent = `⏳ +${Number(ord.amount || 0).toLocaleString("vi-VN")}đ`;

      const titleEl = document.createElement("strong");
      titleEl.style.fontSize = "14px";
      titleEl.textContent = `${ord.customer_label || ""} • Khung: ${ord.frame_name || ord.frame_id}`;

      topLine.append(codeEl, amtBadge, titleEl);

      const sub = document.createElement("div");
      sub.style.fontSize = "12px";
      sub.style.color = "var(--text-muted)";
      sub.style.marginTop = "4px";
      sub.textContent = `🕒 ${(ord.created_at || "").replace("T", " ").slice(0, 19)}`;

      info.append(topLine, sub);
      left.appendChild(info);

      const right = document.createElement("div");
      right.className = "btn-row";
      const confirmBtn = document.createElement("button");
      confirmBtn.type = "button";
      confirmBtn.className = "btn btn-success btn-sm";
      const cashKey = `ord:${ord.order_code}`;
      const isBusy = confirmingCashIds.has(cashKey);
      confirmBtn.disabled = isBusy;
      confirmBtn.textContent = isBusy ? "⏳ Đang xác nhận..." : "💵 Xác nhận đã thu tiền";
      confirmBtn.addEventListener("click", async () => {
        if (confirmingCashIds.has(cashKey)) return;
        confirmingCashIds.add(cashKey);
        confirmBtn.disabled = true;
        confirmBtn.textContent = "⏳ Đang xác nhận...";
        try {
          const r = await adminFetchWithTimeout(
            `/api/admin/orders/${encodeURIComponent(ord.order_code)}/confirm-payment`,
            { method: "POST" },
            15000
          );
          if (handleAdminAuthError(r.status)) return;
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(`HTTP ${r.status}: ${d.detail || "Không thể xác nhận thanh toán"}`);
          showToast(
            d.already_paid
              ? `ℹ️ Mã ${ord.order_code} đã được xác nhận trước đó!`
              : `✅ Đã mở khóa khung cho mã ${ord.order_code}!`
          );
          await fetchBoothSessions();
        } catch (err) {
          showToast("❌ " + ((err && err.message) || "Không thể xác nhận thanh toán"));
        } finally {
          confirmingCashIds.delete(cashKey);
          confirmBtn.disabled = false;
          confirmBtn.textContent = "💵 Xác nhận đã thu tiền";
        }
      });
      right.appendChild(confirmBtn);

      row.append(left, right);
      adminFrameOrdersList.appendChild(row);
    });
  }

  function renderBoothSessions() {
    if (!adminBoothSessionsList) return;
    adminBoothSessionsList.replaceChildren();
    if (!state.boothSessions.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const strong = document.createElement("strong");
      strong.textContent = "Chưa có phiên chụp Photobooth nào";
      empty.appendChild(strong);
      empty.appendChild(document.createTextNode('Bấm "➕ Tạo phiên chụp mới" để mở màn hình chọn gói cho khách!'));
      adminBoothSessionsList.appendChild(empty);
      return;
    }

    state.boothSessions.forEach((bs) => {
      const row = document.createElement("div");
      row.className = "session-manage-row";

      const left = document.createElement("div");
      left.className = "session-manage-left";

      const info = document.createElement("div");
      const titleRow = document.createElement("div");
      titleRow.style.display = "flex";
      titleRow.style.alignItems = "center";
      titleRow.style.gap = "8px";
      titleRow.style.flexWrap = "wrap";

      const codeBadge = document.createElement("span");
      codeBadge.className = "print-code-badge";
      codeBadge.textContent = `#${(bs.session_token || "").slice(0, 6).toUpperCase()}`;

      const stBadge = document.createElement("span");
      stBadge.className = `status-badge ${bs.status === "package_selected" ? "pending" : bs.status === "paid" || bs.status === "completed" ? "paid" : ""}`;
      stBadge.textContent = BOOTH_STATUS_LABELS[bs.status] || bs.status;

      const pkgTxt = document.createElement("strong");
      pkgTxt.style.fontSize = "14px";
      const custHead = [bs.customer_class, bs.customer_name].filter(Boolean).join(" - ");
      const pkgLabel = bs.package_name
        ? `${bs.package_name}${bs.print_package_name ? ` + ${bs.print_package_name}` : ""} (${Number(bs.total_effective_price || bs.package_effective_price || 0).toLocaleString("vi-VN")}đ)`
        : "Chưa chọn gói";
      pkgTxt.textContent = custHead ? `${custHead} • ${pkgLabel}` : pkgLabel;

      titleRow.append(codeBadge, stBadge, pkgTxt);

      const meta = document.createElement("div");
      meta.style.fontSize = "12.5px";
      meta.style.color = "var(--text-muted)";
      meta.style.marginTop = "4px";
      const createdFmt = (bs.created_at || "").replace("T", " ").slice(0, 19);
      const ordPart = bs.order_code ? ` • Mã CK: ${bs.order_code}` : "";
      meta.textContent = `📷 ${bs.photo_count || 0} ảnh${ordPart} • 🕒 ${createdFmt}`;

      info.append(titleRow, meta);
      left.appendChild(info);

      const right = document.createElement("div");
      right.className = "btn-row";

      if (bs.status === "created" || bs.status === "package_selected") {
        const cashBtn = document.createElement("button");
        cashBtn.type = "button";
        cashBtn.className = "btn btn-success btn-sm";
        const cashKey = `sess:${bs.session_token}`;
        const isBusy = confirmingCashIds.has(cashKey);
        cashBtn.disabled = isBusy;
        cashBtn.textContent = isBusy ? "⏳ Đang xác nhận..." : "💵 Xác nhận đã thu tiền";
        cashBtn.addEventListener("click", async () => {
          if (confirmingCashIds.has(cashKey)) return;
          confirmingCashIds.add(cashKey);
          cashBtn.disabled = true;
          cashBtn.textContent = "⏳ Đang xác nhận...";
          try {
            const res = await adminFetchWithTimeout(
              `/api/sessions/${encodeURIComponent(bs.session_token)}/confirm-payment`,
              { method: "POST" },
              15000
            );
            if (handleAdminAuthError(res.status)) return;
            const d = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(`HTTP ${res.status}: ${d.detail || "Không thể xác nhận thanh toán"}`);
            showToast(
              d.already_paid
                ? `ℹ️ Phiên #${bs.session_token.slice(0, 6).toUpperCase()} đã thanh toán trước đó!`
                : `✅ Đã xác nhận thu tiền cho phiên #${bs.session_token.slice(0, 6).toUpperCase()}!`
            );
            await fetchBoothSessions();
          } catch (err) {
            showToast("❌ " + ((err && err.message) || "Không thể xác nhận thanh toán"));
          } finally {
            confirmingCashIds.delete(cashKey);
            cashBtn.disabled = false;
            cashBtn.textContent = "💵 Xác nhận đã thu tiền";
          }
        });
        right.appendChild(cashBtn);
      }

      if (bs.kiosk_url && bs.status !== "completed") {
        const openKiosk = document.createElement("a");
        openKiosk.className = "btn btn-sm";
        openKiosk.href = safeUrl(bs.kiosk_url);
        openKiosk.target = "_blank";
        openKiosk.rel = "noopener";
        openKiosk.textContent = "🔗 Mở Kiosk";
        right.appendChild(openKiosk);
      }

      if (bs.drive_folder_url) {
        const driveBtn = document.createElement("a");
        driveBtn.className = "btn btn-sm";
        driveBtn.href = safeUrl(bs.drive_folder_url);
        driveBtn.target = "_blank";
        driveBtn.rel = "noopener";
        driveBtn.textContent = "📂 Mở Drive";
        right.appendChild(driveBtn);
      }

      if (bs.download_url) {
        const openQr = document.createElement("a");
        openQr.className = "btn btn-primary btn-sm";
        openQr.href = safeUrl(bs.download_url);
        openQr.target = "_blank";
        openQr.rel = "noopener";
        openQr.textContent = "📱 Xem trang QR";
        right.appendChild(openQr);
      }

      row.append(left, right);
      adminBoothSessionsList.appendChild(row);
    });
  }

  if (btnRefreshBoothSessions) {
    btnRefreshBoothSessions.addEventListener("click", async () => {
      await fetchBoothSessions();
      showToast("🔄 Đã cập nhật danh sách phiên chụp!");
    });
  }

  let printQueuePollInFlight = false;
  async function fetchPrintQueue() {
    if (!printQueueList || printQueuePollInFlight) return "skipped";
    printQueuePollInFlight = true;
    try {
      const res = await adminFetchWithTimeout(
        `/api/admin/print-queue?status=${encodeURIComponent(state.printQueueFilter)}&_t=${Date.now()}`,
        {},
        12000
      );
      if (handleAdminAuthError(res.status)) return "auth_error";
      if (!res.ok) {
        return res.status >= 500 || res.status === 429 ? "transient_error" : "error";
      }
      const data = await res.json();
      state.printJobs = data.jobs || [];
      state.awaitingPrintJobs = data.awaiting_payment_jobs || [];
      const pendingCount = Number(data.pending_count || 0);
      const awaitingCount = Number(data.awaiting_payment_count || 0);
      if (printQueuePendingBadge) {
        printQueuePendingBadge.textContent = String(pendingCount);
        printQueuePendingBadge.classList.toggle("hidden", pendingCount <= 0);
      }
      if (printQueueCountPill) {
        printQueueCountPill.textContent = `${pendingCount} đơn chờ in`;
      }
      if (awaitingPrintCountPill) {
        awaitingPrintCountPill.textContent = `${awaitingCount} đơn chờ thanh toán`;
      }
      if (data.revenue_stats) {
        const rs = data.revenue_stats;
        if (revShootAmount) revShootAmount.textContent = `${Number(rs.shoot_revenue || 0).toLocaleString("vi-VN")}đ`;
        if (revShootCount) revShootCount.textContent = `${rs.paid_sessions_count || 0} phiên đã thanh toán`;
        if (revPrintAmount) revPrintAmount.textContent = `${Number(rs.print_revenue || 0).toLocaleString("vi-VN")}đ`;
        if (revPrintCount) revPrintCount.textContent = `${rs.paid_prints_count || 0} đơn in đã thanh toán`;
        if (revTotalAmount) revTotalAmount.textContent = `${Number(rs.total_revenue || 0).toLocaleString("vi-VN")}đ`;
      }
      // Keep only selections still visible
      const visibleIds = new Set(state.printJobs.map((j) => j.id));
      state.selectedPrintJobIds = new Set([...state.selectedPrintJobIds].filter((id) => visibleIds.has(id)));
      // Detect newly arrived paid/pending print jobs during 4s auto-refresh (fallback if SSE missed)
      if (hasLoadedPrintQueueOnce) {
        state.printJobs.forEach((job) => {
          if (job.status === "pending" && !notifiedPrintJobIds.has(job.id)) {
            notifyNewPrintJob({
              job_id: job.id,
              print_code: job.print_code,
              session_code: job.session_code || `PB_${(job.session_token || "").slice(0, 6).toUpperCase()}`,
              order_code: job.source_kind === "print_later" ? job.order_code : null,
              copies: job.copies,
              payment_status: job.payment_status,
            });
          }
        });
      } else {
        state.printJobs.forEach((job) => notifiedPrintJobIds.add(job.id));
        hasLoadedPrintQueueOnce = true;
      }
      renderPrintQueue();
      renderAwaitingPrintQueue();
      return "ok";
    } catch (e) {
      if (!e || e.name !== "AbortError") console.error(e);
      return "transient_error";
    } finally {
      printQueuePollInFlight = false;
    }
  }

  const notifiedPrintJobIds = new Set();
  let hasLoadedPrintQueueOnce = false;

  function playAdminPrintChime() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const now = ctx.currentTime;
      [880, 1174.66].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + idx * 0.12);
        gain.gain.setValueAtTime(0.001, now + idx * 0.12);
        gain.gain.exponentialRampToValueAtTime(0.12, now + idx * 0.12 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.12 + 0.22);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + idx * 0.12);
        osc.stop(now + idx * 0.12 + 0.24);
      });
      setTimeout(() => ctx.close().catch(() => {}), 700);
    } catch (_) {}
  }

  function notifyNewPrintJob(payload) {
    if (!payload) return;
    const key = payload.job_id || payload.print_code;
    if (key && notifiedPrintJobIds.has(key)) return;
    if (key) notifiedPrintJobIds.add(key);
    playAdminPrintChime();
    const sess = payload.session_code || "PB_SESSION";
    const pCode = payload.print_code ? `#${payload.print_code}` : "";
    const ordTag = payload.order_code ? ` (${payload.order_code})` : "";
    const payLabel = payload.payment_status === "free_mode" ? "Free Mode" : "Đã thanh toán";
    showToast(`🖨️ ĐƠN IN MỚI • ${sess} ${pCode}${ordTag} • x${payload.copies || 1} bản • ${payLabel}`);
  }

  function renderAwaitingPrintQueue() {
    if (!awaitingPrintQueueList) return;
    awaitingPrintQueueList.replaceChildren();
    if (!state.awaitingPrintJobs.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const strong = document.createElement("strong");
      strong.textContent = "Không có đơn in nào đang chờ thanh toán";
      empty.appendChild(strong);
      empty.appendChild(
        document.createTextNode('Các đơn khách bấm "Print" trên trang QR nhưng chưa quét VietQR sẽ hiện ở đây để Admin xác nhận tiền mặt nếu cần.')
      );
      awaitingPrintQueueList.appendChild(empty);
      return;
    }

    state.awaitingPrintJobs.forEach((job) => {
      const row = document.createElement("div");
      row.className = "print-job-row";

      const left = document.createElement("div");
      left.className = "print-job-left";

      const thumb = document.createElement("img");
      thumb.className = "print-job-thumb";
      const awaitProxyThumb = `/api/admin/print-queue/${encodeURIComponent(job.id)}/preview`;
      thumb.src = safeUrl(job.thumb_url || awaitProxyThumb);
      thumb.alt = job.print_code;
      thumb.loading = "lazy";

      const info = document.createElement("div");
      const topLine = document.createElement("div");
      topLine.style.display = "flex";
      topLine.style.alignItems = "center";
      topLine.style.gap = "8px";
      topLine.style.flexWrap = "wrap";

      const awaitSessCode = job.session_code || `PB_${(job.session_token || "").slice(0, 6).toUpperCase()}`;
      const awaitSessEl = document.createElement("span");
      awaitSessEl.className = "print-code-badge";
      awaitSessEl.style.background = "#1A1A1A";
      awaitSessEl.style.color = "#FFFFFF";
      awaitSessEl.style.letterSpacing = "0.03em";
      awaitSessEl.textContent = awaitSessCode;

      const custStrong = document.createElement("strong");
      custStrong.style.fontSize = "14px";
      custStrong.textContent = job.customer_label || `Phiên ${awaitSessCode}`;

      const amtPill = document.createElement("span");
      amtPill.className = "status-badge pending";
      amtPill.textContent = `⏳ Chờ ${Number(job.price || 0).toLocaleString("vi-VN")}đ (${job.copies} bản)`;

      topLine.append(awaitSessEl, custStrong, amtPill);

      const subLine = document.createElement("div");
      subLine.style.fontSize = "12px";
      subLine.style.color = "var(--text-muted)";
      subLine.style.marginTop = "4px";
      const createdFmt = (job.created_at || "").replace("T", " ").slice(0, 19);
      const ordStr = job.order_code ? `Mã CK: ${job.order_code} • ` : "";
      subLine.textContent = `${ordStr}${job.print_package_name || ""} • 🕒 ${createdFmt}`;

      info.append(topLine, subLine);
      left.append(thumb, info);

      const right = document.createElement("div");
      right.className = "btn-row";

      const confirmBtn = document.createElement("button");
      confirmBtn.type = "button";
      confirmBtn.className = "btn btn-success btn-sm";
      const cashKey = `pj:${job.id}`;
      const isBusy = confirmingCashIds.has(cashKey);
      confirmBtn.disabled = isBusy;
      confirmBtn.textContent = isBusy ? "⏳ Đang xác nhận..." : "💵 Xác nhận thu tiền mặt";
      confirmBtn.addEventListener("click", async () => {
        if (confirmingCashIds.has(cashKey)) return;
        confirmingCashIds.add(cashKey);
        confirmBtn.disabled = true;
        confirmBtn.textContent = "⏳ Đang xác nhận...";
        try {
          const res = await adminFetchWithTimeout(
            `/api/admin/print-queue/${encodeURIComponent(job.id)}/confirm-payment`,
            { method: "POST" },
            15000
          );
          if (handleAdminAuthError(res.status)) return;
          const d = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(`HTTP ${res.status}: ${d.detail || "Không thể xác nhận thanh toán"}`);
          showToast(
            d.already_paid
              ? `ℹ️ Đơn in #${d.print_job.print_code} đã xác nhận trước đó!`
              : `✅ Đã xác nhận tiền mặt — Cấp mã #${d.print_job.print_code} vào Hàng chờ in!`
          );
          await fetchPrintQueue();
        } catch (err) {
          showToast("❌ " + ((err && err.message) || "Không thể xác nhận thanh toán"));
        } finally {
          confirmingCashIds.delete(cashKey);
          confirmBtn.disabled = false;
          confirmBtn.textContent = "💵 Xác nhận thu tiền mặt";
        }
      });

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "btn btn-danger btn-sm";
      cancelBtn.textContent = "✕ Hủy";
      cancelBtn.addEventListener("click", async () => {
        if (!confirm("Hủy yêu cầu in chưa thanh toán này?")) return;
        try {
          const res = await fetch(`/api/admin/print-queue/${encodeURIComponent(job.id)}/cancel`, { method: "POST" });
          if (handleAdminAuthError(res.status)) return;
          await fetchPrintQueue();
        } catch (err) {
          showToast("❌ " + err.message);
        }
      });

      right.append(confirmBtn, cancelBtn);
      row.append(left, right);
      awaitingPrintQueueList.appendChild(row);
    });
  }

  function renderPrintQueue() {
    if (!printQueueList) return;
    printQueueList.replaceChildren();
    if (chkSelectAllPrintJobs) {
      chkSelectAllPrintJobs.checked =
        state.printJobs.length > 0 && state.printJobs.every((j) => state.selectedPrintJobIds.has(j.id));
    }
    if (!state.printJobs.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      const strong = document.createElement("strong");
      strong.textContent =
        state.printQueueFilter === "pending"
          ? "Chưa có đơn chờ in nào"
          : "Không có đơn in nào ở trạng thái này";
      empty.appendChild(strong);
      empty.appendChild(
        document.createTextNode('Khi khách quét mã QR và bấm "Yêu cầu in ảnh", đơn sẽ hiện ngay tại đây!')
      );
      printQueueList.appendChild(empty);
      return;
    }

    state.printJobs.forEach((job) => {
      const row = document.createElement("div");
      row.className = "print-job-row";

      const left = document.createElement("div");
      left.className = "print-job-left";

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = state.selectedPrintJobIds.has(job.id);
      cb.addEventListener("change", () => {
        if (cb.checked) state.selectedPrintJobIds.add(job.id);
        else state.selectedPrintJobIds.delete(job.id);
        if (chkSelectAllPrintJobs) {
          chkSelectAllPrintJobs.checked =
            state.printJobs.length > 0 && state.printJobs.every((j) => state.selectedPrintJobIds.has(j.id));
        }
      });

      const thumb = document.createElement("img");
      thumb.className = "print-job-thumb";
      const proxyThumb = `/api/admin/print-queue/${encodeURIComponent(job.id)}/preview`;
      thumb.src = safeUrl(job.thumb_url || proxyThumb);
      thumb.alt = job.print_code;
      thumb.loading = "lazy";
      thumb.style.cursor = "pointer";
      thumb.title = "Bấm để xem ảnh in phóng lớn (qua Backend Proxy)";
      thumb.addEventListener("click", () => {
        window.open(safeUrl(job.thumb_url || proxyThumb), "_blank", "noopener");
      });

      const info = document.createElement("div");
      const topLine = document.createElement("div");
      topLine.style.display = "flex";
      topLine.style.alignItems = "center";
      topLine.style.gap = "8px";
      topLine.style.flexWrap = "wrap";

      const sessCode = job.session_code || `PB_${(job.session_token || "").slice(0, 6).toUpperCase()}`;
      const sessBadge = document.createElement("strong");
      sessBadge.className = "print-code-badge";
      sessBadge.style.background = "#1A1A1A";
      sessBadge.style.color = "#FFFFFF";
      sessBadge.style.fontWeight = "800";
      sessBadge.style.letterSpacing = "0.03em";
      sessBadge.textContent = sessCode;

      const codeEl = document.createElement("span");
      codeEl.className = "print-code-badge";
      codeEl.textContent = `#${job.print_code}`;

      topLine.append(sessBadge, codeEl);

      if (job.source_kind === "print_later" && job.order_code) {
        const orderBadge = document.createElement("span");
        orderBadge.className = "pill";
        orderBadge.style.fontSize = "11.5px";
        orderBadge.style.fontWeight = "700";
        orderBadge.textContent = `🧾 ${job.order_code}`;
        topLine.appendChild(orderBadge);
      }

      const custEl = document.createElement("strong");
      custEl.style.fontSize = "14px";
      custEl.textContent = job.customer_label || `Phiên ${sessCode}`;

      const fmtEl = document.createElement("span");
      fmtEl.className = "pill";
      fmtEl.style.fontSize = "11.5px";
      fmtEl.textContent = job.format_type === "strip_2x6" ? "Strip ghép đôi 1200×1800" : "Khổ 4×6 (1200×1800)";

      const copiesEl = document.createElement("strong");
      copiesEl.style.fontSize = "13.5px";
      copiesEl.textContent = `🖨️ x${job.copies} bản`;

      const payEl = document.createElement("span");
      payEl.className = "status-badge paid";
      const srcTag = job.source_kind === "bundled" ? " • Kèm gói" : job.source_kind === "print_later" ? " • Mua thêm" : "";
      payEl.textContent =
        job.payment_status === "free_mode"
          ? "🎁 Free Mode"
          : `✅ Đã thanh toán${srcTag}`;

      const stEl = document.createElement("span");
      stEl.className = `status-badge ${job.status}`;
      stEl.textContent =
        job.status === "pending" ? "⏳ Chờ in" : job.status === "printed" ? "✅ Đã in" : "✕ Đã hủy";

      topLine.append(custEl, fmtEl, copiesEl, payEl, stEl);

      const subLine = document.createElement("div");
      subLine.style.fontSize = "12px";
      subLine.style.color = "var(--text-muted)";
      subLine.style.marginTop = "4px";
      const createdFmt = (job.created_at || "").replace("T", " ").slice(0, 19);
      const fileLabel = job.drive_file_name || `${sessCode}_final.png`;
      const storageTag = job.storage_label
        ? ` • ${job.storage_label}`
        : job.storage_mode === "cloudinary" || job.final_image_url
        ? " • ☁️ Cloudinary • Sẵn sàng"
        : job.file_available === false
        ? " • ⚠️ Ảnh cũ mất file"
        : " • 💾 Sẵn sàng";
      subLine.textContent = `📄 ${fileLabel}${storageTag}${job.print_package_name ? ` • ${job.print_package_name}` : ""} • 🕒 ${createdFmt}`;

      info.append(topLine, subLine);
      left.append(cb, thumb, info);

      const right = document.createElement("div");
      right.className = "btn-row";

      // Verified fetch-based download button: checks response.ok + Content-Type (NEVER saves `download.json`!)
      const dlSingle = document.createElement("button");
      dlSingle.type = "button";
      dlSingle.className = "btn btn-primary btn-sm";
      if (job.file_available === false) {
        dlSingle.disabled = true;
        dlSingle.textContent = "⚠️ Ảnh cũ mất file";
        dlSingle.title = "Ảnh cũ này không còn trên máy chủ/Cloudinary (bị bỏ qua khi nén ZIP)";
      } else {
        dlSingle.textContent = "⬇️ Tải ảnh in";
        dlSingle.addEventListener("click", async () => {
          await downloadSinglePrintJobFile(job, dlSingle);
        });
      }
      right.appendChild(dlSingle);

      if (job.status === "pending") {
        const markOneBtn = document.createElement("button");
        markOneBtn.type = "button";
        markOneBtn.className = "btn btn-success btn-sm";
        markOneBtn.textContent = "✅ Đã in";
        markOneBtn.addEventListener("click", async () => {
          markOneBtn.disabled = true;
          setButtonSpinnerLabel(markOneBtn, true, "Đang lưu...");
          try {
            await markPrintJobsPrinted([job.id]);
          } finally {
            markOneBtn.disabled = false;
            markOneBtn.textContent = "✅ Đã in";
          }
        });
        right.appendChild(markOneBtn);

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-danger btn-sm";
        cancelBtn.textContent = "✕ Hủy đơn";
        cancelBtn.addEventListener("click", async () => {
          if (!confirm(`Hủy đơn in #${job.print_code}?`)) return;
          cancelBtn.disabled = true;
          setButtonSpinnerLabel(cancelBtn, true, "Đang hủy...");
          try {
            const res = await adminFetchWithTimeout(
              `/api/admin/print-queue/${encodeURIComponent(job.id)}/cancel`,
              { method: "POST" },
              15000
            );
            if (handleAdminAuthError(res.status)) return;
            if (!res.ok) throw new Error("Không thể hủy đơn");
            showToast(`✕ Đã hủy đơn #${job.print_code}`);
            await fetchPrintQueue();
          } catch (err) {
            showToast("❌ " + err.message);
          } finally {
            cancelBtn.disabled = false;
            cancelBtn.textContent = "✕ Hủy đơn";
          }
        });
        right.appendChild(cancelBtn);
      }

      row.append(left, right);
      printQueueList.appendChild(row);
    });
  }

  async function downloadSinglePrintJobFile(job, btnEl) {
    if (!job || !job.id) return;
    if (btnEl) {
      btnEl.disabled = true;
      setButtonSpinnerLabel(btnEl, true, "Đang tải...");
    }
    try {
      const url = safeUrl(job.direct_download_url || `/api/admin/print-queue/${encodeURIComponent(job.id)}/download`);
      const res = await adminFetchWithTimeout(url, { method: "GET" }, 60000);
      if (handleAdminAuthError(res.status)) return;
      const ctype = (res.headers.get("content-type") || "").toLowerCase();
      if (!res.ok || ctype.includes("application/json") || ctype.includes("text/html")) {
        const errData = ctype.includes("application/json") ? await res.json().catch(() => ({})) : {};
        throw new Error(errData.detail || "Ảnh cũ mất file hoặc chưa sẵn sàng để tải in!");
      }
      const blob = await res.blob();
      if (!blob || blob.size < 1024) {
        throw new Error("File ảnh tải về rỗng hoặc bị hỏng!");
      }
      const cd = res.headers.get("content-disposition") || "";
      const matchFn = cd.match(/filename="?([^"]+)"?/i);
      const fname = (matchFn && matchFn[1]) || `${job.session_code || job.print_code}_final.png`;
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = blobUrl;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 6000);
      showToast(`⬇️ Đã tải ảnh in ${fname} (300 DPI)!`);
    } catch (err) {
      showToast("❌ " + ((err && err.message) || "Không thể tải ảnh in"));
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = "⬇️ Tải ảnh in";
      }
    }
  }

  async function markPrintJobsPrinted(ids) {
    try {
      const res = await fetch("/api/admin/print-queue/mark-printed", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_ids: ids }),
      });
      if (handleAdminAuthError(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể đánh dấu đã in");
      state.selectedPrintJobIds.clear();
      showToast(`✅ Đã đánh dấu ${data.updated || 0} đơn là Đã in!`);
      await fetchPrintQueue();
    } catch (err) {
      showToast("❌ " + err.message);
    }
  }

  if (printQueueFilterTabs) {
    printQueueFilterTabs.querySelectorAll(".cat-pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.printQueueFilter = btn.getAttribute("data-pq-status") || "pending";
        printQueueFilterTabs.querySelectorAll(".cat-pill-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.selectedPrintJobIds.clear();
        fetchPrintQueue();
      });
    });
  }

  if (chkSelectAllPrintJobs) {
    chkSelectAllPrintJobs.addEventListener("change", () => {
      if (chkSelectAllPrintJobs.checked) {
        state.printJobs.forEach((j) => state.selectedPrintJobIds.add(j.id));
      } else {
        state.selectedPrintJobIds.clear();
      }
      renderPrintQueue();
    });
  }

  if (btnRefreshPrintQueue) {
    btnRefreshPrintQueue.addEventListener("click", async () => {
      await fetchPrintQueue();
      showToast("🔄 Đã cập nhật Hàng chờ in!");
    });
  }

  if (btnExportPrintZip) {
    btnExportPrintZip.addEventListener("click", async () => {
      const ids = [...state.selectedPrintJobIds];
      btnExportPrintZip.disabled = true;
      setButtonSpinnerLabel(btnExportPrintZip, true, "Đang đóng gói ZIP (300 DPI)...");
      try {
        const res = await adminFetchWithTimeout(
          "/api/admin/print-queue/export-zip",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ job_ids: ids }),
          },
          90000
        );
        if (handleAdminAuthError(res.status)) return;
        const ctype = (res.headers.get("content-type") || "").toLowerCase();
        if (!res.ok || ctype.includes("application/json") || ctype.includes("text/html")) {
          const errD = ctype.includes("application/json") ? await res.json().catch(() => ({})) : {};
          throw new Error(errD.detail || "Không thể xuất file ZIP (các đơn có thể bị mất ảnh cũ)");
        }
        const skippedCnt = Number(res.headers.get("x-print-skipped") || 0);
        const addedCnt = Number(res.headers.get("x-print-added") || 0);
        const blob = await res.blob();
        if (!blob || blob.size < 100) {
          throw new Error("File ZIP trả về rỗng!");
        }
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `Photobooth_PrintBatch_300DPI_${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "")}.zip`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 6000);
        const skipNote = skippedCnt > 0 ? ` (đã bỏ qua ${skippedCnt} đơn cũ mất file)` : "";
        showToast(`📦 Đã tải ZIP gồm ${addedCnt || "các"} ảnh in 300 DPI${skipNote}!`);
      } catch (err) {
        showToast("❌ " + ((err && err.message) || "Không thể xuất file ZIP"));
      } finally {
        btnExportPrintZip.disabled = false;
        btnExportPrintZip.textContent = "📦 Tải file ZIP in cả đợt";
      }
    });
  }

  if (btnMarkPrintedBulk) {
    btnMarkPrintedBulk.addEventListener("click", async () => {
      const ids = [...state.selectedPrintJobIds];
      const msg = ids.length
        ? `Đánh dấu ${ids.length} đơn in đã chọn là "Đã in"?`
        : 'Đánh dấu TOÀN BỘ đơn đang chờ trong hàng chờ là "Đã in"?';
      if (!confirm(msg)) return;
      await markPrintJobsPrinted(ids);
    });
  }

  // ---------- SSE Live Updates ----------
  function connectSSE() {
    if (sseSource) {
      try {
        sseSource.close();
      } catch (_) {}
      sseSource = null;
    }
    const es = new EventSource("/api/events");
    sseSource = es;
    es.onmessage = (event) => {
      if (document.hidden) return;
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "sessions_updated") fetchSessions();
        if (msg.type === "frames_updated") fetchFrames();
        if (msg.type === "settings_updated") {
          if (!switchUpdateInFlight && msg.data && typeof msg.data === "object") {
            applyMasterSwitchesUI(msg.data, true);
          } else if (!switchUpdateInFlight) {
            fetchTetherStatus();
          }
          fetchPackages();
        }
        if (msg.type === "packages_updated" || msg.type === "print_packages_updated") fetchPackages();
        if (msg.type === "tether_updated" && !switchUpdateInFlight) {
          if (msg.data && typeof msg.data === "object" && "camera_tether_mode" in msg.data) {
            applyMasterSwitchesUI(msg.data, true);
          } else {
            fetchTetherStatus();
          }
        }
        if (msg.type === "booth_sessions_updated" || msg.type === "order_paid") fetchBoothSessions();
        if (msg.type === "print_queue_updated") {
          if (msg.notify) notifyNewPrintJob(msg);
          fetchPrintQueue();
        }
      } catch (_) {}
    };
  }

  // ---------- Sequential Non-Overlapping Admin Polling (setTimeout + visibilitychange + backoff) ----------
  function scheduleNextAdminPoll(delayMs = ADMIN_POLL_NORMAL_MS) {
    clearAdminPollTimeout();
    if (!adminPollActive || document.hidden || adminAppShell.classList.contains("hidden")) {
      return;
    }
    adminPollTimer = setTimeout(() => {
      adminPollTimer = null;
      runAdminPollCycle();
    }, delayMs);
  }

  async function runAdminPollCycle() {
    if (!adminPollActive || isPolling || document.hidden || adminAppShell.classList.contains("hidden")) {
      return;
    }
    if (frameUploadInFlight) {
      // Defer background polling cleanly while uploading/processing a frame so Render 512MB stays focused & silent
      scheduleNextAdminPoll(5000);
      return;
    }
    clearAdminPollTimeout();
    isPolling = true;
    let hadTransientErr = false;
    let authFailed = false;
    try {
      // Run sequentially (never bursts concurrent connections on Render Free 512MB)
      if (!switchUpdateInFlight) {
        const rTether = await fetchTetherStatus();
        if (rTether === "auth_error") {
          authFailed = true;
          return;
        }
        if (rTether === "transient_error") hadTransientErr = true;
      }

      const rQueue = await fetchPrintQueue();
      if (rQueue === "auth_error") {
        authFailed = true;
        return;
      }
      if (rQueue === "transient_error") hadTransientErr = true;

      // Only poll booth sessions when the Sessions tab is open (SSE already pushes real-time updates)
      const sessionsTab = document.getElementById("tab-sessions");
      if (sessionsTab && !sessionsTab.classList.contains("hidden")) {
        const rSess = await fetchBoothSessions();
        if (rSess === "auth_error") {
          authFailed = true;
          return;
        }
        if (rSess === "transient_error") hadTransientErr = true;
      }
    } finally {
      isPolling = false;
      if (authFailed || !adminPollActive || document.hidden || adminAppShell.classList.contains("hidden")) {
        return;
      }
      if (hadTransientErr) {
        pollFailStreak += 1;
        const backoffMs = pollFailStreak === 1 ? ADMIN_POLL_BACKOFF_1_MS : ADMIN_POLL_BACKOFF_MAX_MS;
        scheduleNextAdminPoll(backoffMs);
      } else {
        pollFailStreak = 0;
        scheduleNextAdminPoll(ADMIN_POLL_NORMAL_MS);
      }
    }
  }

  function startAdminPolling() {
    adminPollActive = true;
    pollFailStreak = 0;
    if (!document.hidden) {
      scheduleNextAdminPoll(ADMIN_POLL_NORMAL_MS);
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (!adminPollActive || adminAppShell.classList.contains("hidden")) return;
    if (document.hidden) {
      // Pause polling while tab is hidden to save Render Free RAM/CPU
      clearAdminPollTimeout();
    } else {
      // Immediately fetch 1 fresh snapshot on return, then resume 12s cadence
      pollFailStreak = 0;
      runAdminPollCycle();
    }
  });

  // ---------- Admin Auth Flow & Boot ----------
  let sseStarted = false;

  async function enterAdminApp(meta) {
    const adm = meta.admin || {};
    adminIdentityPill.textContent = `🛡️ ${adm.identifier || adm.email || "Admin"}`;
    const cloudLabel = meta.storage_mode === "cloudinary" ? "☁️ Cloudinary" : "💾 Lưu Local";
    const dbLabel = meta.db_mode === "postgresql" ? "🐘 PostgreSQL" : "🗄️ SQLite";
    adminStorageBadge.textContent = `Lưu khung vĩnh viễn: ${cloudLabel} • ${dbLabel}`;

    adminLoginAlert.classList.add("hidden");
    adminLoginGate.classList.add("hidden");
    adminAppShell.classList.remove("hidden");

    // Stagger initial loads in 2 light waves so Render Free doesn't get hit by 7 parallel requests on boot
    await Promise.all([
      fetchTetherStatus(),
      fetchPrintQueue(),
      fetchInfoAndSettings(),
    ]);
    await Promise.all([
      fetchFrames(),
      fetchPackages(),
      fetchSessions(),
      fetchBoothSessions(),
    ]);
    renderStage();
    if (!sseStarted) {
      sseStarted = true;
      connectSSE();
    }
    startAdminPolling();
  }

  formAdminLogin.addEventListener("submit", async (e) => {
    e.preventDefault();
    adminLoginAlert.classList.add("hidden");
    const username = adminUsernameInput.value.trim();
    const password = adminPasswordInput.value;
    if (!username || !password) return;

    btnAdminLoginSubmit.disabled = true;
    btnAdminLoginSubmit.textContent = "⏳ Đang xác thực Admin...";
    try {
      const res = await fetch("/auth/admin-login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Đăng nhập Admin thất bại");

      adminPasswordInput.value = "";
      const meRes = await fetch("/api/admin/me");
      const meData = await meRes.json();
      await enterAdminApp(meData);
      showToast("🛡️ Đăng nhập Quản trị viên thành công!");
    } catch (err) {
      adminLoginAlert.textContent = "⚠️ " + err.message;
      adminLoginAlert.classList.remove("hidden");
    } finally {
      btnAdminLoginSubmit.disabled = false;
      btnAdminLoginSubmit.textContent = "🔐 Đăng nhập Quản trị";
    }
  });

  btnAdminLogout.addEventListener("click", async () => {
    stopAdminPolling();
    try {
      await fetch("/auth/admin-logout", { method: "POST" });
    } catch (_) {}
    adminAppShell.classList.add("hidden");
    adminLoginGate.classList.remove("hidden");
    adminPasswordInput.value = "";
    showToast("🚪 Đã đăng xuất Quản trị viên!");
  });

  (async function init() {
    try {
      const res = await fetch("/api/admin/me");
      const data = await res.json();
      if (!data.authenticated) {
        adminAppShell.classList.add("hidden");
        adminLoginGate.classList.remove("hidden");
        if (!data.admin_configured) {
          adminLoginAlert.textContent =
            "⚠️ Chưa cấu hình tài khoản Admin trên máy chủ. Hãy thêm biến môi trường ADMIN_USERNAME và ADMIN_PASSWORD rồi khởi động lại.";
          adminLoginAlert.classList.remove("hidden");
        }
        return;
      }
      await enterAdminApp(data);
    } catch (e) {
      console.error(e);
    }
  })();
})();
