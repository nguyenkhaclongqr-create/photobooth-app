(() => {
  // ---------- Filter Definitions (shared between Live Camera CSS + Canvas + Backend) ----------
  const FILTERS = {
    original: {
      label: "✨ Gốc",
      css: "none",
      rosyOverlay: 0,
      warmOverlay: 0,
      coolOverlay: 0,
    },
    bw_korean: {
      label: "🖤 B&W Hàn Quốc",
      css: "grayscale(1) contrast(1.18) brightness(1.06)",
      rosyOverlay: 0,
      warmOverlay: 0,
      coolOverlay: 0,
    },
    peach_soft: {
      label: "🍑 Peach Soft",
      css: "brightness(1.08) contrast(0.95) saturate(1.12)",
      rosyOverlay: 0.12,
      warmOverlay: 0,
      coolOverlay: 0,
    },
    vintage_film: {
      label: "🎞️ Vintage Film",
      css: "brightness(1.03) contrast(0.96) saturate(0.84) sepia(0.24)",
      rosyOverlay: 0,
      warmOverlay: 0.13,
      coolOverlay: 0,
    },
    cool_tone: {
      label: "❄️ Cool Tone",
      css: "brightness(1.05) contrast(1.08) saturate(0.96)",
      rosyOverlay: 0,
      warmOverlay: 0,
      coolOverlay: 0.11,
    },
    // Backwards-compatible aliases
    korean_rosy: {
      label: "🍑 Peach Soft",
      css: "brightness(1.08) contrast(0.95) saturate(1.12)",
      rosyOverlay: 0.12,
      warmOverlay: 0,
      coolOverlay: 0,
    },
    warm_vintage: {
      label: "🎞️ Vintage Film",
      css: "brightness(1.03) contrast(0.96) saturate(0.84) sepia(0.24)",
      rosyOverlay: 0,
      warmOverlay: 0.13,
      coolOverlay: 0,
    },
    bw_classic: {
      label: "🖤 B&W Hàn Quốc",
      css: "grayscale(1) contrast(1.18) brightness(1.06)",
      rosyOverlay: 0,
      warmOverlay: 0,
      coolOverlay: 0,
    },
    clean_fresh: {
      label: "❄️ Cool Tone",
      css: "brightness(1.05) contrast(1.08) saturate(0.96)",
      rosyOverlay: 0,
      warmOverlay: 0,
      coolOverlay: 0.11,
    },
  };

  const CATEGORY_LABELS = {
    daily: "Ngày thường",
    christmas: "Giáng sinh",
    tet: "Tết",
    mid_autumn: "Trung thu",
  };

  const SESSION_PHASE = Object.freeze({
    IDLE: "IDLE",
    CAPTURING: "CAPTURING",
    SELECTING_FRAME: "SELECTING_FRAME",
    COMPLETING: "COMPLETING",
    DONE: "DONE",
  });

  const state = {
    user: null,
    sessions: [],
    frames: [],
    selectedCategory: "all",
    packages: [],
    printPackages: [],
    selectedPackageId: null,
    selectedPrintPackageId: "", // "" = no hardcopy print (soft copy only)
    unlockedPackageIds: new Set(),
    pkgTimeLeftSec: 90,
    pkgTimerRunning: false,
    pkgShotsTaken: 0,
    album: [],
    capturedPhotos: [], // Authoritative in-memory captured/uploaded photos for the active boothToken
    selectedSessionId: null,
    cameraSessionId: null,
    selectedFrameId: null,
    selectedSlotPhotos: [], // Fixed-length array (length === frame.slot_count): [{photoId, photoIndex, zoom, offset_x, offset_y}]
    selectedPhotos: [], // Synced mirror of selectedSlotPhotos.map(s => s.photoId || null)
    activeSlotIndex: -1, // Currently highlighted slot on canvas/strip (-1 = none)
    previewFilter: "original",
    footerText: "",
    footerColor: "auto",
    footerBgMode: "transparent", // "transparent" (text only) | "pill" (rounded background)
    footerX: 0.5,
    footerY: 0.5,
    footerScale: 1.0,
    footerRotation: 0,
    footerSelected: false,
    stickers: [], // [{id, type, x, y, size, rotation}] normalized 0..1 + degrees
    selectedStickerId: null,
    swapSlotIndex: null,
    activeCropSlotIdx: -1,
    panMode: false,
    slotCrops: [], // Synced mirror of [{zoom, offset_x, offset_y}] per slot index
    pricingEnabled: true,
    freeWatermarkEnabled: false,
    unlockedFrameIds: new Set(),
    activeOrderCodeByFrame: {}, // frame_id -> paid order_code
    pendingOrder: null, // {order_code, frame_id}
    exporting: false,
    lastExportFailed: false,

    // Live camera & Mall Booth Kiosk Wizard state (8 Screens)
    sessionPhase: SESSION_PHASE.IDLE,
    currentScreen: 1,
    boothToken: null,
    boothSession: null,
    captureEnded: false,
    autoShooting: false,
    frameSelectTimeLeftSec: 90,
    frameSelectDeadline: null,
    frameSelectLocked: false,
    s8ResetLeftSec: 60,
    s8CompletedData: null,
    buyMoreSelectedPrintId: "",
    buyMoreJobId: null,
    submittingPackage: false,
    submittingPrint: false,
    mediaStream: null,
    facingMode: "user",
    mirror: true,
    timerSeconds: 5,
    targetShotCount: 6,
    cameraFilter: "original",
    capturing: false,
  };

  const imageCache = new Map();
  const trackedObjectUrls = new Set();

  function createTrackedObjectUrl(blob) {
    if (!blob || typeof URL === "undefined" || typeof URL.createObjectURL !== "function") return "";
    try {
      const u = URL.createObjectURL(blob);
      trackedObjectUrls.add(u);
      return u;
    } catch (_) {
      return "";
    }
  }

  function revokeTrackedObjectUrl(url) {
    if (!url || typeof url !== "string" || !url.startsWith("blob:")) return;
    if (trackedObjectUrls.has(url)) trackedObjectUrls.delete(url);
    try {
      URL.revokeObjectURL(url);
    } catch (_) {}
  }

  function revokeAllTrackedObjectUrls() {
    trackedObjectUrls.forEach((u) => {
      try {
        URL.revokeObjectURL(u);
      } catch (_) {}
    });
    trackedObjectUrls.clear();
  }

  window.addEventListener("beforeunload", revokeAllTrackedObjectUrls);

  // DOM: Login Gate & App Shell
  const loginGate = document.getElementById("loginGate");
  const loginStudioTitle = document.getElementById("loginStudioTitle");
  const loginAlert = document.getElementById("loginAlert");
  const authTabs = document.getElementById("authTabs");
  const formLogin = document.getElementById("formLogin");
  const formRegister = document.getElementById("formRegister");
  const loginIdentifier = document.getElementById("loginIdentifier");
  const loginPassword = document.getElementById("loginPassword");
  const btnLocalLoginSubmit = document.getElementById("btnLocalLoginSubmit");
  const regFullName = document.getElementById("regFullName");
  const regIdentifier = document.getElementById("regIdentifier");
  const regPassword = document.getElementById("regPassword");
  const regPasswordConfirm = document.getElementById("regPasswordConfirm");
  const btnRegisterSubmit = document.getElementById("btnRegisterSubmit");
  const appShell = document.getElementById("appShell");
  const studioTitle = document.getElementById("studioTitle");
  const userChip = document.getElementById("userChip");
  const userAvatarImg = document.getElementById("userAvatarImg");
  const userAvatarFallback = document.getElementById("userAvatarFallback");
  const userNameText = document.getElementById("userNameText");
  const btnLogout = document.getElementById("btnLogout");
  const btnOpenAlbum = document.getElementById("btnOpenAlbum");
  const albumCountBadge = document.getElementById("albumCountBadge");

  // DOM: 8-Screen Kiosk Wizard Controls & Shoot/Print Packages
  const kioskProgressWrap = document.getElementById("kioskProgressWrap");
  const btnWizardBack = document.getElementById("btnWizardBack");
  const kioskDots = document.getElementById("kioskDots");
  const kioskStepLabel = document.getElementById("kioskStepLabel");
  const kioskViewport = document.getElementById("kioskViewport");
  const boothSessionBadge = document.getElementById("boothSessionBadge");
  const frameSelectTimerPill = document.getElementById("frameSelectTimerPill");

  const btnStartKiosk = document.getElementById("btnStartKiosk");
  const btnScreen2Back = document.getElementById("btnScreen2Back");
  const btnScreen2Next = document.getElementById("btnScreen2Next");
  const btnScreen3Back = document.getElementById("btnScreen3Back");
  const btnScreen3Next = document.getElementById("btnScreen3Next");
  const btnScreen4Back = document.getElementById("btnScreen4Back");

  // Screen 5: Full-Screen VietQR
  const screen5StatusPill = document.getElementById("screen5StatusPill");
  const screen5QrImg = document.getElementById("screen5QrImg");
  const screen5ItemLabel = document.getElementById("screen5ItemLabel");
  const screen5Amount = document.getElementById("screen5Amount");
  const screen5BankName = document.getElementById("screen5BankName");
  const screen5AccountNo = document.getElementById("screen5AccountNo");
  const screen5AccountName = document.getElementById("screen5AccountName");
  const screen5OrderCode = document.getElementById("screen5OrderCode");
  const btnScreen5CopyCode = document.getElementById("btnScreen5CopyCode");
  const btnScreen5RetryPoll = document.getElementById("btnScreen5RetryPoll");
  const btnScreen5Payos = document.getElementById("btnScreen5Payos");
  const btnScreen5Back = document.getElementById("btnScreen5Back");

  const activePackagePill = document.getElementById("activePackagePill");
  const packageGrid = document.getElementById("packageGrid");
  const customerNameInput = document.getElementById("customerNameInput");
  const customerClassInput = document.getElementById("customerClassInput");
  const activePrintPackagePill = document.getElementById("activePrintPackagePill");
  const printPackageGrid = document.getElementById("printPackageGrid");
  const packageCheckoutBreakdown = document.getElementById("packageCheckoutBreakdown");
  const packageCheckoutTotal = document.getElementById("packageCheckoutTotal");
  const btnConfirmPackageAndPay = document.getElementById("btnConfirmPackageAndPay");
  const packageSessionTimerBar = document.getElementById("packageSessionTimerBar");
  const pkgTimerName = document.getElementById("pkgTimerName");
  const pkgShotsProgress = document.getElementById("pkgShotsProgress");
  const pkgPerShotPill = document.getElementById("pkgPerShotPill");
  const pkgDurationClock = document.getElementById("pkgDurationClock");
  const btnStartPkgTimer = document.getElementById("btnStartPkgTimer");
  const btnResetPkgTimer = document.getElementById("btnResetPkgTimer");
  const btnPkgTimerChip = document.getElementById("btnPkgTimerChip");

  // DOM: Intake & Camera
  const trayStatusPill = document.getElementById("trayStatusPill");
  const paneCamera = document.getElementById("paneCamera");
  const paneUpload = document.getElementById("paneUpload");
  const cameraVideo = document.getElementById("cameraVideo");
  const cameraPlaceholder = document.getElementById("cameraPlaceholder");
  const captureZeroTimeoutOverlay = document.getElementById("captureZeroTimeoutOverlay");
  const btnCaptureTimeoutRestart = document.getElementById("btnCaptureTimeoutRestart");
  const btnCaptureTimeoutHome = document.getElementById("btnCaptureTimeoutHome");
  const cameraFlash = document.getElementById("cameraFlash");
  const cameraCountdown = document.getElementById("cameraCountdown");
  const shotReviewOverlay = document.getElementById("shotReviewOverlay");
  const shotReviewImg = document.getElementById("shotReviewImg");
  const shotReviewBadge = document.getElementById("shotReviewBadge");
  const camFilterBadge = document.getElementById("camFilterBadge");
  const btnStartCamera = document.getElementById("btnStartCamera");
  const btnStopCamera = document.getElementById("btnStopCamera");
  const btnToggleMirror = document.getElementById("btnToggleMirror");
  const btnSwitchCam = document.getElementById("btnSwitchCam");
  const timerRow = document.getElementById("timerRow");
  const shotCountRow = document.getElementById("shotCountRow");
  const liveFilterRow = document.getElementById("liveFilterRow");
  const btnCapture = document.getElementById("btnCapture");
  const btnAutoShoot = document.getElementById("btnAutoShoot");
  const btnRetakeLastShot = document.getElementById("btnRetakeLastShot");
  const captureCanvas = document.getElementById("captureCanvas");

  // DOM: Upload & Photo Tray
  const uploadDropzone = document.getElementById("uploadDropzone");
  const uploadPhotosInput = document.getElementById("uploadPhotosInput");
  const sessionsMiniBar = document.getElementById("sessionsMiniBar");
  const pickPhotosHeading = document.getElementById("pickPhotosHeading");
  const selectedCountPill = document.getElementById("selectedCountPill");
  const btnAutoPick = document.getElementById("btnAutoPick");
  const btnClearPick = document.getElementById("btnClearPick");
  const btnOpenPhotoPicker = document.getElementById("btnOpenPhotoPicker");
  const s7ExtraPhotosNotice = document.getElementById("s7ExtraPhotosNotice");
  const photoPickerModal = document.getElementById("photoPickerModal");
  const btnClosePhotoPicker = document.getElementById("btnClosePhotoPicker");
  const photoPickerTitle = document.getElementById("photoPickerTitle");
  const photoPickerSubtitle = document.getElementById("photoPickerSubtitle");
  const photoPickerCountPill = document.getElementById("photoPickerCountPill");
  const modalSlotSelectorBar = document.getElementById("modalSlotSelectorBar");
  const photoPickerModalGrid = document.getElementById("photoPickerModalGrid");
  const btnModalAutoPick = document.getElementById("btnModalAutoPick");
  const btnModalClearPick = document.getElementById("btnModalClearPick");
  const btnConfirmPhotoPicker = document.getElementById("btnConfirmPhotoPicker");
  const photoGrid = document.getElementById("photoGrid");
  const s7SlotSelectorBar = document.getElementById("s7SlotSelectorBar");
  const screen7PhotoStrip = document.getElementById("screen7PhotoStrip");
  const readyToFrameBanner = document.getElementById("readyToFrameBanner");
  const readyBannerTitle = document.getElementById("readyBannerTitle");
  const btnGoToFrame = document.getElementById("btnGoToFrame");
  const goToFrameHint = document.getElementById("goToFrameHint");

  // DOM: Studio (Frames, Filters, Caption, Stickers, Preview)
  const stepStudio = document.getElementById("stepStudio");
  const frameCategoryTabs = document.getElementById("frameCategoryTabs");
  const frameGrid = document.getElementById("frameGrid");
  const frameCountPill = document.getElementById("frameCountPill");
  const previewFilterRow = document.getElementById("previewFilterRow");
  const footerCaptionInput = document.getElementById("footerCaptionInput");
  const btnClearFooterText = document.getElementById("btnClearFooterText");
  const footerBgModeRow = document.getElementById("footerBgModeRow");
  const footerColorRow = document.getElementById("footerColorRow");
  const stickerPalette = document.getElementById("stickerPalette");
  const stickerControls = document.getElementById("stickerControls");
  const stickerSizeRange = document.getElementById("stickerSizeRange");
  const btnRemoveSelectedSticker = document.getElementById("btnRemoveSelectedSticker");
  const btnClearAllStickers = document.getElementById("btnClearAllStickers");
  const previewCanvas = document.getElementById("previewCanvas");
  const previewHint = document.getElementById("previewHint");
  const slotCropBar = document.getElementById("slotCropBar");
  const slotCropTitle = document.getElementById("slotCropTitle");
  const btnTogglePanMode = document.getElementById("btnTogglePanMode");
  const btnResetSlotCrop = document.getElementById("btnResetSlotCrop");
  const slotZoomRange = document.getElementById("slotZoomRange");
  const slotZoomVal = document.getElementById("slotZoomVal");
  const btnExport = document.getElementById("btnExport");

  // DOM: VietQR Modal
  const vietqrModal = document.getElementById("vietqrModal");
  const btnCloseVietqrModal = document.getElementById("btnCloseVietqrModal");
  const vietqrImg = document.getElementById("vietqrImg");
  const vietqrStatusPill = document.getElementById("vietqrStatusPill");
  const vietqrFrameName = document.getElementById("vietqrFrameName");
  const vietqrAmount = document.getElementById("vietqrAmount");
  const vietqrBankInfo = document.getElementById("vietqrBankInfo");
  const vietqrAccountNo = document.getElementById("vietqrAccountNo");
  const vietqrAccountName = document.getElementById("vietqrAccountName");
  const vietqrOrderCode = document.getElementById("vietqrOrderCode");
  const btnCopyOrderCode = document.getElementById("btnCopyOrderCode");
  const btnPayosCheckout = document.getElementById("btnPayosCheckout");

  // DOM: Screen 8 (QR Result & Buy More Print Modal)
  const tabS8Photo = document.getElementById("tabS8Photo");
  const tabS8Gif = document.getElementById("tabS8Gif");
  const s8ResultImg = document.getElementById("s8ResultImg");
  const s8GifImg = document.getElementById("s8GifImg");
  const s8QrImg = document.getElementById("s8QrImg");
  const s8QrUrl = document.getElementById("s8QrUrl");
  const s8PrintBox = document.getElementById("s8PrintBox");
  const s8PrepaidBadge = document.getElementById("s8PrepaidBadge");
  const btnS8BuyMorePrint = document.getElementById("btnS8BuyMorePrint");
  const btnS8DirectDownload = document.getElementById("btnS8DirectDownload");
  const btnS8VideoDownload = document.getElementById("btnS8VideoDownload");
  const btnS8FinishHome = document.getElementById("btnS8FinishHome");
  const s8AutoResetNote = document.getElementById("s8AutoResetNote");

  const buyMorePrintModal = document.getElementById("buyMorePrintModal");
  const btnCloseBuyMorePrint = document.getElementById("btnCloseBuyMorePrint");
  const buyMorePrintStepSelect = document.getElementById("buyMorePrintStepSelect");
  const buyMorePrintOptions = document.getElementById("buyMorePrintOptions");
  const btnConfirmBuyMorePrint = document.getElementById("btnConfirmBuyMorePrint");
  const buyMorePrintStepQr = document.getElementById("buyMorePrintStepQr");
  const buyMoreQrStatusPill = document.getElementById("buyMoreQrStatusPill");
  const buyMoreQrImg = document.getElementById("buyMoreQrImg");
  const buyMoreQrBank = document.getElementById("buyMoreQrBank");
  const buyMoreQrAccountNo = document.getElementById("buyMoreQrAccountNo");
  const buyMoreQrAccountName = document.getElementById("buyMoreQrAccountName");
  const buyMoreQrAmount = document.getElementById("buyMoreQrAmount");
  const buyMoreQrOrderCode = document.getElementById("buyMoreQrOrderCode");
  const btnCopyBuyMoreCode = document.getElementById("btnCopyBuyMoreCode");

  // DOM: Modals (Album & Legacy Preview)
  const exportModal = document.getElementById("exportModal");
  const exportModalTitle = document.getElementById("exportModalTitle");
  const exportSizePill = document.getElementById("exportSizePill");
  const exportExpiryBadge = document.getElementById("exportExpiryBadge");
  const btnCloseExportModal = document.getElementById("btnCloseExportModal");
  const tabExportPhoto = document.getElementById("tabExportPhoto");
  const tabExportGif = document.getElementById("tabExportGif");
  const exportResultImg = document.getElementById("exportResultImg");
  const exportGifImg = document.getElementById("exportGifImg");
  const exportQrImg = document.getElementById("exportQrImg");
  const exportQrUrl = document.getElementById("exportQrUrl");
  const btnDirectDownload = document.getElementById("btnDirectDownload");
  const btnMp4Download = document.getElementById("btnMp4Download");
  const btnGifDownload = document.getElementById("btnGifDownload");

  const albumModal = document.getElementById("albumModal");
  const btnCloseAlbumModal = document.getElementById("btnCloseAlbumModal");
  const albumGrid = document.getElementById("albumGrid");

  const toastEl = document.getElementById("toast");
  const ctx = previewCanvas.getContext("2d");

  const BOOTH_STORAGE_KEY = "smc_active_booth_token";
  const MODES_STORAGE_KEY = "pb_last_valid_modes";
  const PHOTO_STORAGE_PREFIX = "pb_photos_";

  function hydrateLastValidModes() {
    try {
      const raw = sessionStorage.getItem(MODES_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed.pricingEnabled === "boolean") {
        state.pricingEnabled = parsed.pricingEnabled;
      }
      if (parsed && typeof parsed.freeWatermarkEnabled === "boolean") {
        state.freeWatermarkEnabled = parsed.freeWatermarkEnabled;
      }
    } catch (_) {}
  }

  function persistLastValidModes() {
    try {
      sessionStorage.setItem(
        MODES_STORAGE_KEY,
        JSON.stringify({
          pricingEnabled: Boolean(state.pricingEnabled),
          freeWatermarkEnabled: Boolean(state.freeWatermarkEnabled),
        })
      );
    } catch (_) {}
  }
  hydrateLastValidModes();
  const FRAME_DEADLINE_PREFIX = "pb_frame_deadline_";
  const CAPTURE_DEADLINE_PREFIX = "pb_capture_deadline_";
  const FRAME_SELECT_DURATION_MS = 90000;

  function clearAllStoredSessionPhotos() {
    try {
      const toRemove = [];
      for (let i = 0; i < sessionStorage.length; i++) {
        const k = sessionStorage.key(i);
        if (k && k.startsWith(PHOTO_STORAGE_PREFIX)) toRemove.push(k);
      }
      toRemove.forEach((k) => sessionStorage.removeItem(k));
    } catch (_) {}
  }

  function getFrameSelectDeadlineKey(tok = state.boothToken) {
    const cleanTok = String(
      tok ||
        (state.boothSession && (state.boothSession.session_token || state.boothSession.session_code)) ||
        state.selectedSessionId ||
        ""
    ).trim();
    if (!cleanTok) return "";
    return `${FRAME_DEADLINE_PREFIX}${cleanTok}`;
  }

  function getCaptureDeadlineKey(tok = state.boothToken) {
    const cleanTok = String(
      tok ||
        (state.boothSession && (state.boothSession.session_token || state.boothSession.session_code)) ||
        state.selectedSessionId ||
        ""
    ).trim();
    if (!cleanTok) return "";
    return `${CAPTURE_DEADLINE_PREFIX}${cleanTok}`;
  }

  function getPackageCaptureDurationSec(pkg = getSelectedPackage()) {
    const raw = Number((pkg && (pkg.capture_seconds || pkg.shoot_duration_sec)) || 90);
    return Number.isFinite(raw) && raw > 0 ? Math.round(raw) : 90;
  }

  function getStoredCaptureDeadline(tok = state.boothToken) {
    const key = getCaptureDeadlineKey(tok);
    if (!key) return null;
    try {
      const raw = sessionStorage.getItem(key);
      if (!raw) return null;
      const parsed = Number(raw);
      return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
    } catch (_) {
      return null;
    }
  }

  function clearAllCaptureDeadlines() {
    state.captureDeadline = null;
    try {
      const toRemove = [];
      for (let i = 0; i < sessionStorage.length; i++) {
        const k = sessionStorage.key(i);
        if (k && k.startsWith(CAPTURE_DEADLINE_PREFIX)) toRemove.push(k);
      }
      toRemove.forEach((k) => sessionStorage.removeItem(k));
    } catch (_) {}
  }

  function getOrCreateCaptureDeadline(pkg = getSelectedPackage(), tok = state.boothToken) {
    const stored = getStoredCaptureDeadline(tok);
    if (stored) {
      state.captureDeadline = stored;
      return stored;
    }
    if (Number.isFinite(state.captureDeadline) && state.captureDeadline > 0) {
      return state.captureDeadline;
    }
    const durationSec = Math.max(getPackageCaptureDurationSec(pkg), Number(state.pkgTimeLeftSec || 0));
    const freshDeadline = Date.now() + durationSec * 1000;
    state.captureDeadline = freshDeadline;
    const key = getCaptureDeadlineKey(tok);
    if (key) {
      try {
        sessionStorage.setItem(key, String(freshDeadline));
      } catch (_) {}
    }
    return freshDeadline;
  }

  function clearAllFrameSelectDeadlines() {
    state.frameSelectDeadline = null;
    try {
      const toRemove = [];
      for (let i = 0; i < sessionStorage.length; i++) {
        const k = sessionStorage.key(i);
        if (k && k.startsWith(FRAME_DEADLINE_PREFIX)) toRemove.push(k);
      }
      toRemove.forEach((k) => sessionStorage.removeItem(k));
    } catch (_) {}
  }

  function getOrCreateFrameSelectDeadline(tok = state.boothToken) {
    const key = getFrameSelectDeadlineKey(tok);
    if (key) {
      try {
        const raw = sessionStorage.getItem(key);
        if (raw) {
          const parsed = Number(raw);
          if (Number.isFinite(parsed) && parsed > 0) {
            state.frameSelectDeadline = parsed;
            return parsed;
          }
        }
      } catch (_) {}
    }
    if (Number.isFinite(state.frameSelectDeadline) && state.frameSelectDeadline > 0) {
      return state.frameSelectDeadline;
    }
    const freshDeadline = Date.now() + FRAME_SELECT_DURATION_MS;
    state.frameSelectDeadline = freshDeadline;
    if (key) {
      try {
        sessionStorage.setItem(key, String(freshDeadline));
      } catch (_) {}
    }
    return freshDeadline;
  }

  function persistSessionPhotosToStorage(tok = state.boothToken) {
    const cleanTok = String(tok || "").trim();
    if (!cleanTok) return;
    const key = `${PHOTO_STORAGE_PREFIX}${cleanTok}`;
    const payloadFull = {
      token: cleanTok,
      sessionId: state.selectedSessionId || state.cameraSessionId || "",
      photos: (state.capturedPhotos || []).map((p) => ({
        filename: p.filename,
        url: p.url || "",
        thumb_url: p.thumb_url || p.url || "",
        data_url: p.data_url || "",
      })),
      selectedPhotos: [...(state.selectedPhotos || [])],
      selectedSlotPhotos: (state.selectedSlotPhotos || []).map((s) =>
        s
          ? {
              photoId: s.photoId || null,
              photoIndex: Number.isInteger(s.photoIndex) ? s.photoIndex : -1,
              zoom: Number(s.zoom || 1.0),
              offset_x: Number(s.offset_x || 0.0),
              offset_y: Number(s.offset_y || 0.0),
            }
          : createEmptySlotEntry()
      ),
    };
    try {
      sessionStorage.setItem(key, JSON.stringify(payloadFull));
    } catch (_) {
      // QuotaExceededError fallback: strip heavy data_url and keep clean filenames + server URLs
      try {
        const light = {
          ...payloadFull,
          photos: payloadFull.photos.map((p) => ({
            filename: p.filename,
            url: p.url,
            thumb_url: p.thumb_url,
          })),
        };
        sessionStorage.setItem(key, JSON.stringify(light));
      } catch (_) {}
    }
  }

  function restoreSessionPhotosFromStorage(tok = state.boothToken) {
    const cleanTok = String(tok || "").trim();
    if (!cleanTok) return false;
    try {
      const raw = sessionStorage.getItem(`${PHOTO_STORAGE_PREFIX}${cleanTok}`);
      if (!raw) return false;
      const parsed = JSON.parse(raw);
      if (!parsed || parsed.token !== cleanTok || !Array.isArray(parsed.photos)) return false;
      if (parsed.photos.length > 0 && (!state.capturedPhotos || state.capturedPhotos.length === 0)) {
        state.capturedPhotos = parsed.photos.filter((p) => p && p.filename);
      }
      if (parsed.sessionId && !state.selectedSessionId) {
        state.selectedSessionId = parsed.sessionId;
        state.cameraSessionId = parsed.sessionId;
      }
      if (
        Array.isArray(parsed.selectedSlotPhotos) &&
        parsed.selectedSlotPhotos.length > 0 &&
        getFilledSlotCount() === 0
      ) {
        state.selectedSlotPhotos = parsed.selectedSlotPhotos.map((s) => ({
          photoId: (s && s.photoId) || null,
          photoIndex: s && Number.isInteger(s.photoIndex) ? s.photoIndex : -1,
          zoom: Number((s && s.zoom) || 1.0),
          offset_x: Number((s && s.offset_x) || 0.0),
          offset_y: Number((s && s.offset_y) || 0.0),
        }));
        syncMirrorsFromSlotPhotos();
      } else if (
        Array.isArray(parsed.selectedPhotos) &&
        parsed.selectedPhotos.length > 0 &&
        getFilledSlotCount() === 0
      ) {
        state.selectedSlotPhotos = parsed.selectedPhotos.map((fn) => ({
          photoId: fn || null,
          photoIndex: -1,
          zoom: 1.0,
          offset_x: 0.0,
          offset_y: 0.0,
        }));
        syncMirrorsFromSlotPhotos();
      }
      return state.capturedPhotos.length > 0;
    } catch (_) {
      return false;
    }
  }

  function createEmptySlotEntry() {
    return { photoId: null, photoIndex: -1, zoom: 1.0, offset_x: 0.0, offset_y: 0.0 };
  }

  function resolvePhotoIndexInSession(filename) {
    if (!filename) return -1;
    const session = getSelectedSession();
    const list = session && Array.isArray(session.photos) ? session.photos : state.capturedPhotos || [];
    return list.findIndex((p) => p && p.filename === filename);
  }

  function syncMirrorsFromSlotPhotos() {
    const arr = Array.isArray(state.selectedSlotPhotos) ? state.selectedSlotPhotos : [];
    state.selectedPhotos = arr.map((s) => (s && s.photoId ? s.photoId : null));
    state.slotCrops = arr.map((s) => {
      if (!s) return { zoom: 1.0, offset_x: 0.0, offset_y: 0.0 };
      return s;
    });
    state.swapSlotIndex = state.activeSlotIndex >= 0 ? state.activeSlotIndex : null;
  }

  function ensureSelectedSlotArrayLength(neededCount = getRequiredSlotCount()) {
    const target = Math.max(1, Number(neededCount || 0));
    const prev = Array.isArray(state.selectedSlotPhotos) ? state.selectedSlotPhotos : [];
    const next = [];
    for (let i = 0; i < target; i++) {
      const cur = prev[i];
      if (cur && typeof cur === "object") {
        const pid = cur.photoId || null;
        next.push({
          photoId: pid,
          photoIndex: pid ? resolvePhotoIndexInSession(pid) : -1,
          zoom: Number(cur.zoom || 1.0),
          offset_x: Number(cur.offset_x || 0.0),
          offset_y: Number(cur.offset_y || 0.0),
        });
      } else {
        next.push(createEmptySlotEntry());
      }
    }
    state.selectedSlotPhotos = next;
    if (state.activeSlotIndex >= target) state.activeSlotIndex = -1;
    if (state.activeCropSlotIdx >= target) state.activeCropSlotIdx = -1;
    syncMirrorsFromSlotPhotos();
    return state.selectedSlotPhotos;
  }

  function getFilledSlotCount(neededCount = getRequiredSlotCount()) {
    const target = Math.max(1, Number(neededCount || 0));
    const arr = Array.isArray(state.selectedSlotPhotos) ? state.selectedSlotPhotos : [];
    let cnt = 0;
    const limit = Math.min(target, arr.length);
    for (let i = 0; i < limit; i++) {
      if (arr[i] && arr[i].photoId) cnt += 1;
    }
    return cnt;
  }

  function getSlotIndicesForPhoto(filename, neededCount = getRequiredSlotCount()) {
    if (!filename) return [];
    const target = Math.max(1, Number(neededCount || 0));
    const arr = Array.isArray(state.selectedSlotPhotos) ? state.selectedSlotPhotos : [];
    const out = [];
    const limit = Math.min(target, arr.length);
    for (let i = 0; i < limit; i++) {
      if (arr[i] && arr[i].photoId === filename) out.push(i);
    }
    return out;
  }

  function getFirstEmptySlotIndex(neededCount = getRequiredSlotCount()) {
    const target = Math.max(1, Number(neededCount || 0));
    ensureSelectedSlotArrayLength(target);
    for (let i = 0; i < target; i++) {
      if (!state.selectedSlotPhotos[i] || !state.selectedSlotPhotos[i].photoId) return i;
    }
    return -1;
  }

  function setActiveSlotIndex(idx) {
    const needed = getRequiredSlotCount();
    if (idx === null || idx === undefined || idx < 0 || idx >= needed) {
      state.activeSlotIndex = -1;
      state.swapSlotIndex = null;
    } else {
      state.activeSlotIndex = idx;
      state.swapSlotIndex = idx;
    }
  }

  function resetAllSlots(neededCount = getRequiredSlotCount()) {
    const target = Math.max(0, Number(neededCount || 0));
    state.selectedSlotPhotos = [];
    for (let i = 0; i < target; i++) {
      state.selectedSlotPhotos.push(createEmptySlotEntry());
    }
    state.activeSlotIndex = -1;
    state.activeCropSlotIdx = -1;
    syncMirrorsFromSlotPhotos();
  }

  function assignPhotoToSlot(slotIdx, filename, { resetCrop = true } = {}) {
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    if (slotIdx < 0 || slotIdx >= needed || !filename) return false;
    const prev = state.selectedSlotPhotos[slotIdx] || createEmptySlotEntry();
    const pIdx = resolvePhotoIndexInSession(filename);
    state.selectedSlotPhotos[slotIdx] = {
      photoId: filename,
      photoIndex: pIdx,
      zoom: resetCrop ? 1.0 : Number(prev.zoom || 1.0),
      offset_x: resetCrop ? 0.0 : Number(prev.offset_x || 0.0),
      offset_y: resetCrop ? 0.0 : Number(prev.offset_y || 0.0),
    };
    syncMirrorsFromSlotPhotos();
    persistSessionPhotosToStorage();
    return true;
  }

  function clearSlot(slotIdx) {
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    if (slotIdx < 0 || slotIdx >= needed) return;
    state.selectedSlotPhotos[slotIdx] = createEmptySlotEntry();
    if (state.activeCropSlotIdx === slotIdx) {
      state.activeCropSlotIdx = -1;
    }
    syncMirrorsFromSlotPhotos();
    persistSessionPhotosToStorage();
  }

  function swapSlots(a, b) {
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    if (a < 0 || b < 0 || a >= needed || b >= needed || a === b) return;
    const tmp = state.selectedSlotPhotos[a];
    state.selectedSlotPhotos[a] = state.selectedSlotPhotos[b];
    state.selectedSlotPhotos[b] = tmp;
    syncMirrorsFromSlotPhotos();
    persistSessionPhotosToStorage();
  }

  function appendPhotoToFirstEmptySlot(filename, neededCount) {
    if (!filename) return;
    const target = Math.max(1, Number(neededCount || getRequiredSlotCount() || 4));
    ensureSelectedSlotArrayLength(target);
    if (getSlotIndicesForPhoto(filename, target).length > 0) return;
    const emptyIdx = getFirstEmptySlotIndex(target);
    if (emptyIdx !== -1) {
      state.selectedSlotPhotos[emptyIdx] = {
        photoId: filename,
        photoIndex: resolvePhotoIndexInSession(filename),
        zoom: 1.0,
        offset_x: 0.0,
        offset_y: 0.0,
      };
      syncMirrorsFromSlotPhotos();
    }
  }

  function createLightweightJpegDataUrl(sourceCanvas, maxSide = 1200, quality = 0.75) {
    try {
      const sw = sourceCanvas.naturalWidth || sourceCanvas.width || 1200;
      const sh = sourceCanvas.naturalHeight || sourceCanvas.height || 900;
      const scale = Math.min(1, maxSide / Math.max(sw, sh));
      const tw = Math.max(2, Math.round(sw * scale));
      const th = Math.max(2, Math.round(sh * scale));
      const tmp = document.createElement("canvas");
      tmp.width = tw;
      tmp.height = th;
      const tctx = tmp.getContext("2d");
      tctx.drawImage(sourceCanvas, 0, 0, tw, th);
      return tmp.toDataURL("image/jpeg", quality);
    } catch (_) {
      return "";
    }
  }

  function fileToLightweightJpegDataUrl(file, maxSide = 1200, quality = 0.78) {
    return new Promise((resolve) => {
      try {
        const reader = new FileReader();
        reader.onload = () => {
          const img = new Image();
          img.onload = () => resolve(createLightweightJpegDataUrl(img, maxSide, quality));
          img.onerror = () => resolve("");
          img.src = reader.result;
        };
        reader.onerror = () => resolve("");
        reader.readAsDataURL(file);
      } catch (_) {
        resolve("");
      }
    });
  }

  function collectPhotoFallbackPayloads(filenames, includeDataUrls = false) {
    const session = getSelectedSession();
    const sessPhotos = session && Array.isArray(session.photos) ? session.photos : [];
    const byName = new Map();
    sessPhotos.forEach((p) => {
      if (p && p.filename) byName.set(p.filename, p);
    });
    (state.capturedPhotos || []).forEach((p) => {
      if (p && p.filename) {
        const existing = byName.get(p.filename) || {};
        byName.set(p.filename, {
          ...existing,
          ...p,
          url: p.url || existing.url || "",
          data_url: p.data_url || existing.data_url || "",
        });
      }
    });

    const photoUrls = {};
    const photoDataUrls = {};
    const uniqueNames = Array.from(new Set((filenames || []).filter(Boolean)));
    // Adaptive compression so even 10-photo recovery payloads stay compact (< 2.5MB, zero 413 Payload Too Large)
    const fallbackMaxSide = uniqueNames.length > 6 ? 1280 : 1400;
    const fallbackQuality = uniqueNames.length > 6 ? 0.80 : 0.84;
    uniqueNames.forEach((fn) => {
      const item = byName.get(fn);
      if (!item) return;
      const u = String(item.url || "").trim();
      if (u.startsWith("https://res.cloudinary.com/")) {
        photoUrls[fn] = u;
      }
      const needsInline = includeDataUrls || !u || u.startsWith("data:image/");
      if (!needsInline) return;
      const cachedImg = (u && imageCache.get(u)) || (item.thumb_url && imageCache.get(item.thumb_url));
      if (item.data_url && String(item.data_url).startsWith("data:image/")) {
        // Re-compress oversized data_url (> 360KB) if we have the decoded image in cache
        if (String(item.data_url).length > 360000 && cachedImg && cachedImg.complete && cachedImg.naturalWidth > 0) {
          const compact = createLightweightJpegDataUrl(cachedImg, fallbackMaxSide, fallbackQuality);
          photoDataUrls[fn] = compact && compact.startsWith("data:image/") ? compact : item.data_url;
        } else {
          photoDataUrls[fn] = item.data_url;
        }
        return;
      }
      if (u.startsWith("data:image/")) {
        photoDataUrls[fn] = u;
        return;
      }
      if (cachedImg && cachedImg.complete && cachedImg.naturalWidth > 0) {
        const rendered = createLightweightJpegDataUrl(cachedImg, fallbackMaxSide, fallbackQuality);
        if (rendered && rendered.startsWith("data:image/")) {
          photoDataUrls[fn] = rendered;
        }
      }
    });
    return { photoUrls, photoDataUrls };
  }

  function ensureSmartAutoFillSlots(neededCount = getRequiredSlotCount()) {
    const session = getSelectedSession();
    const available = session && Array.isArray(session.photos) ? session.photos : [];
    const validSet = new Set(available.map((p) => p.filename));
    const target = Math.max(1, Number(neededCount || 0));
    ensureSelectedSlotArrayLength(target);

    // 1. Preserve every valid existing slot assignment in its EXACT slot index (NEVER shift slots!)
    const usedSet = new Set();
    for (let i = 0; i < target; i++) {
      const entry = state.selectedSlotPhotos[i];
      if (entry && entry.photoId && validSet.has(entry.photoId)) {
        entry.photoIndex = resolvePhotoIndexInSession(entry.photoId);
        usedSet.add(entry.photoId);
      } else {
        state.selectedSlotPhotos[i] = createEmptySlotEntry();
      }
    }

    // 2. Fill ONLY empty slots using unused capturedPhotos in capture order
    if (available.length > 0) {
      for (let i = 0; i < target; i++) {
        if (state.selectedSlotPhotos[i].photoId) continue;
        const candidate = available.find((p) => p && p.filename && !usedSet.has(p.filename));
        if (!candidate) break;
        usedSet.add(candidate.filename);
        state.selectedSlotPhotos[i] = {
          photoId: candidate.filename,
          photoIndex: resolvePhotoIndexInSession(candidate.filename),
          zoom: 1.0,
          offset_x: 0.0,
          offset_y: 0.0,
        };
      }
    }

    syncMirrorsFromSlotPhotos();
    persistSessionPhotosToStorage();
  }

  function saveActiveBoothToken(tok) {
    try {
      if (tok) {
        sessionStorage.setItem(BOOTH_STORAGE_KEY, tok);
        const curUrl = new URL(window.location.href);
        if (curUrl.searchParams.get("booth") !== tok) {
          curUrl.searchParams.set("booth", tok);
          window.history.replaceState({}, "", curUrl.pathname + curUrl.search);
        }
      } else {
        sessionStorage.removeItem(BOOTH_STORAGE_KEY);
        window.history.replaceState({}, "", "/");
      }
    } catch (_) {}
  }

  function loadStoredBoothToken() {
    try {
      return (sessionStorage.getItem(BOOTH_STORAGE_KEY) || "").trim();
    } catch (_) {
      return "";
    }
  }

  async function fetchWithTimeout(url, options = {}, timeoutMs = 25000) {
    // Dedicated per-request AbortController (never shared across requests) with explicit timeout reason
    const controller = new AbortController();
    const tid = setTimeout(() => {
      try {
        controller.abort(new Error(`Request timeout (${timeoutMs}ms): ${url}`));
      } catch (_) {
        controller.abort();
      }
    }, timeoutMs);
    try {
      return await fetch(url, { ...options, signal: controller.signal });
    } finally {
      clearTimeout(tid);
    }
  }

  const MAX_POLL_RETRIES = 10;
  let screen5PollInFlight = false;
  let screen5PollFailCount = 0;
  let framePollInFlight = false;
  let framePollFailCount = 0;
  let buyMorePollInFlight = false;
  let buyMorePollFailCount = 0;

  let toastTimer = null;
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

  function handleAuthFailure(status) {
    if (status === 401) {
      stopCamera();
      state.user = null;
      appShell.classList.add("hidden");
      loginGate.classList.remove("hidden");
      showToast("⚠️ Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại bằng Google.");
      return true;
    }
    return false;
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
        if (img.complete && img.naturalWidth > 0) {
          imageCache.set(url, img);
          resolve(img);
        } else {
          reject(new Error("Ảnh không hợp lệ (0px)"));
        }
      };
      img.onerror = reject;
      img.src = url;
    });
  }

  async function downloadVerifiedFile(url, fallbackFilename = "photobooth_final.png", triggerBtn = null) {
    const cleanUrl = safeUrl(url);
    if (!cleanUrl || cleanUrl === "#") {
      showToast("⚠️ File đã hết hạn lưu trữ hoặc không còn tồn tại.");
      return false;
    }
    const prevDisabled = triggerBtn ? triggerBtn.disabled : false;
    if (triggerBtn) triggerBtn.disabled = true;
    try {
      const res = await fetchWithTimeout(cleanUrl, { cache: "no-store" }, 25000);
      if (handleAuthFailure(res.status)) return false;
      if (res.status === 404 || res.status === 410) {
        showToast("⚠️ File đã hết hạn lưu trữ hoặc không còn tồn tại.");
        return false;
      }
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Không thể tải file (HTTP ${res.status})`);
      }
      const ctype = (res.headers.get("content-type") || "").toLowerCase();
      if (ctype.includes("text/html") || ctype.includes("application/json")) {
        throw new Error("File tải về không hợp lệ (không phải ảnh/video).");
      }
      const blob = await res.blob();
      if (!blob || blob.size <= 0) {
        throw new Error("File tải về bị trống (0 byte).");
      }
      let filename = fallbackFilename;
      const cd = res.headers.get("content-disposition") || "";
      const fnMatch = cd.match(/filename\*=UTF-8''([^;\n]+)|filename="?([^";\n]+)"?/i);
      if (fnMatch) {
        const parsed = decodeURIComponent((fnMatch[1] || fnMatch[2] || "").trim());
        if (parsed) filename = parsed;
      }
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = filename;
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      setTimeout(() => {
        a.remove();
        URL.revokeObjectURL(objUrl);
      }, 1500);
      return true;
    } catch (err) {
      const msg =
        err && err.name === "AbortError"
          ? "Tải file quá thời gian, vui lòng bấm thử lại!"
          : (err && err.message) || "Không thể tải file!";
      showToast("❌ " + msg);
      return false;
    } finally {
      if (triggerBtn) triggerBtn.disabled = prevDisabled;
    }
  }

  function getSelectedSession() {
    const serverSess = state.sessions.find((s) => s.id === state.selectedSessionId) || null;
    const localPhotos = Array.isArray(state.capturedPhotos) ? state.capturedPhotos : [];
    if (serverSess && Array.isArray(serverSess.photos) && serverSess.photos.length > 0) {
      // Merge server photos + any local capturedPhotos (deduplicated by filename) so auto-fill NEVER misses recent captures
      const merged = serverSess.photos.map((sp) => ({ ...sp }));
      if (localPhotos.length > 0) {
        const localByName = new Map(localPhotos.map((p) => [p.filename, p]));
        const seen = new Set();
        merged.forEach((sp) => {
          seen.add(sp.filename);
          const lp = localByName.get(sp.filename);
          if (lp && lp.data_url && !sp.data_url) sp.data_url = lp.data_url;
        });
        localPhotos.forEach((lp) => {
          if (lp && lp.filename && !seen.has(lp.filename)) {
            seen.add(lp.filename);
            merged.push({
              filename: lp.filename,
              url: lp.url || lp.data_url || "",
              thumb_url: lp.thumb_url || lp.url || lp.data_url || "",
              data_url: lp.data_url || "",
            });
          }
        });
      }
      return {
        ...serverSess,
        photo_count: merged.length,
        photos: merged,
      };
    }
    if (localPhotos.length > 0) {
      const sid =
        state.selectedSessionId ||
        state.cameraSessionId ||
        (state.boothSession && state.boothSession.photo_folder_id) ||
        (state.boothToken ? `Booth_${state.boothToken}` : "local_session");
      return {
        id: sid,
        name: sid,
        photo_count: localPhotos.length,
        photos: localPhotos.map((p) => ({
          filename: p.filename,
          url: p.url || p.data_url || "",
          thumb_url: p.thumb_url || p.url || p.data_url || "",
          data_url: p.data_url || "",
        })),
      };
    }
    return serverSess;
  }

  function getSelectedFrame() {
    return state.frames.find((f) => f.id === state.selectedFrameId) || null;
  }

  function getRequiredSlotCount() {
    const frame = getSelectedFrame();
    return frame && frame.slots && frame.slots.length > 0 ? frame.slots.length : 4;
  }

  // ---------- Web Audio Shutter & Countdown Beep ----------
  let audioCtx = null;
  function getAudioCtx() {
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) audioCtx = new Ctx();
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function playCountdownBeep(finalTick = false) {
    try {
      const ac = getAudioCtx();
      if (!ac) return;
      const osc = ac.createOscillator();
      const gain = ac.createGain();
      osc.type = "sine";
      osc.frequency.value = finalTick ? 980 : 660;
      gain.gain.setValueAtTime(0.11, ac.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ac.currentTime + 0.12);
      osc.connect(gain);
      gain.connect(ac.destination);
      osc.start();
      osc.stop(ac.currentTime + 0.13);
    } catch (_) {}
  }

  function playShutterSound() {
    try {
      const ac = getAudioCtx();
      if (!ac) return;
      // Short crisp noise burst ("tách")
      const bufferSize = Math.floor(ac.sampleRate * 0.065);
      const buffer = ac.createBuffer(1, bufferSize, ac.sampleRate);
      const data = buffer.getChannelData(0);
      for (let i = 0; i < bufferSize; i++) {
        data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (bufferSize * 0.22));
      }
      const noise = ac.createBufferSource();
      noise.buffer = buffer;

      const filter = ac.createBiquadFilter();
      filter.type = "bandpass";
      filter.frequency.value = 1800;

      const gain = ac.createGain();
      gain.gain.setValueAtTime(0.32, ac.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ac.currentTime + 0.065);

      noise.connect(filter);
      filter.connect(gain);
      gain.connect(ac.destination);
      noise.start();
    } catch (_) {}
  }

  function triggerFlashEffect() {
    cameraFlash.classList.add("active");
    requestAnimationFrame(() => {
      setTimeout(() => cameraFlash.classList.remove("active"), 45);
    });
  }

  // ---------- Auth Tabs, Local Register & Local Login ----------
  let sseConnected = false;

  function showAuthAlert(msg) {
    loginAlert.textContent = msg;
    loginAlert.classList.remove("hidden");
  }

  function hideAuthAlert() {
    loginAlert.textContent = "";
    loginAlert.classList.add("hidden");
  }

  authTabs.querySelectorAll(".auth-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.getAttribute("data-auth-tab");
      authTabs.querySelectorAll(".auth-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      hideAuthAlert();
      if (target === "register") {
        formLogin.classList.add("hidden");
        formRegister.classList.remove("hidden");
      } else {
        formRegister.classList.add("hidden");
        formLogin.classList.remove("hidden");
      }
    });
  });

  async function enterAuthenticatedApp(user) {
    state.user = user;
    const displayName = user.name || user.email || user.identifier || "Sinh viên";
    userNameText.textContent = displayName;
    userChip.title = user.email || user.identifier || displayName;
    if (customerNameInput && !customerNameInput.value.trim() && user.name) {
      customerNameInput.value = user.name;
    }

    if (user.picture) {
      userAvatarImg.src = user.picture;
      userAvatarImg.classList.remove("hidden");
      userAvatarFallback.classList.add("hidden");
    } else {
      userAvatarImg.classList.add("hidden");
      userAvatarFallback.textContent = displayName.trim()[0].toUpperCase();
      userAvatarFallback.classList.remove("hidden");
    }

    hideAuthAlert();
    loginGate.classList.add("hidden");
    appShell.classList.remove("hidden");

    // Load lightweight Step 1-4 data first; load heavier frames/sessions/album in background so they NEVER delay session boot!
    await Promise.all([
      fetchModes(),
      fetchPackages(),
      fetchPrintPackages(),
    ]);
    fetchFrames();
    fetchSessions(false);
    fetchAlbum();
    await initBoothSession(false);
    if (!sseConnected) {
      sseConnected = true;
      connectSSE();
    }
  }

  // ---------- 8-Screen Full-Screen Kiosk Wizard Controller ----------
  const SCREEN_TITLES = {
    1: "Chào mừng",
    2: "Nhập Tên & Lớp",
    3: "Chọn Gói Chụp",
    4: "Chọn Gói In",
    5: "Thanh toán VietQR",
    6: "Chụp ảnh",
    7: "Chọn Khung & Filter",
    8: "Nhận mã QR",
  };

  let frameSelectTimerHandle = null;
  let frameSelectTimeoutHandled = false;
  let isFrameSelectionLocked = false;
  let isCompleting = false;

  function setSessionPhase(nextPhase) {
    if (!Object.values(SESSION_PHASE).includes(nextPhase)) return;
    const prev = state.sessionPhase;
    state.sessionPhase = nextPhase;
    if (prev !== nextPhase) {
      console.log(`[Kiosk] SessionPhase: ${prev} -> ${nextPhase}`);
    }
    if (nextPhase === SESSION_PHASE.IDLE) {
      state.captureEnded = false;
      state.lastExportFailed = false;
      captureTimeExpired = false;
      captureTimeoutHandled = false;
      frameSelectTimeoutHandled = false;
      isCompleting = false;
      state.exporting = false;
      setFrameStudioEditingLocked(false);
    } else if (nextPhase === SESSION_PHASE.CAPTURING) {
      state.captureEnded = false;
      setFrameStudioEditingLocked(false);
    } else if (nextPhase === SESSION_PHASE.SELECTING_FRAME) {
      state.captureEnded = true;
      stopPackageSessionTimer();
      cancelPerShotCountdown();
      state.autoShooting = false;
      isCapturing = false;
      state.capturing = false;
    } else if (nextPhase === SESSION_PHASE.COMPLETING) {
      isCompleting = true;
      state.exporting = true;
      setFrameStudioEditingLocked(true);
    } else if (nextPhase === SESSION_PHASE.DONE) {
      stopPackageSessionTimer();
      cancelPerShotCountdown();
      stopFrameSelectTimer();
      isCompleting = false;
      state.exporting = false;
      setFrameStudioEditingLocked(false);
    }
  }
  let screen5PollTimer = null;
  let s8ResetTimer = null;
  let s8VideoPollTimer = null;
  let s8ResetPaused = false;
  let userNavigatedPastWelcome = false;
  let buyMorePollTimer = null;

  function stopFrameSelectTimer() {
    if (frameSelectTimerHandle) {
      clearTimeout(frameSelectTimerHandle);
      frameSelectTimerHandle = null;
    }
  }

  function setFrameStudioEditingLocked(locked) {
    const isLocked = Boolean(locked);
    isFrameSelectionLocked = isLocked;
    state.frameSelectLocked = isLocked;
    if (stepStudio) {
      stepStudio.classList.toggle("is-time-locked", isLocked);
    }
    if (footerCaptionInput) {
      footerCaptionInput.disabled = isLocked;
    }
    if (slotZoomRange) {
      slotZoomRange.disabled = isLocked;
    }
    if (stickerSizeRange && isLocked) {
      stickerSizeRange.disabled = true;
    }
    if (isLocked) {
      closePhotoPickerModal();
      state.panMode = false;
      setActiveSlotIndex(-1);
    }
  }

  function renderFrameSelectTimerPill(remainingSec, customExpiredText = "") {
    if (!frameSelectTimerPill) return;
    const sec = Math.max(0, Math.ceil(Number(remainingSec) || 0));
    state.frameSelectTimeLeftSec = sec;
    if (sec <= 0) {
      frameSelectTimerPill.textContent = customExpiredText || "🔒 Hết giờ chọn khung: 00:00";
      frameSelectTimerPill.classList.add("low", "expired");
    } else {
      frameSelectTimerPill.textContent = `⏱️ Thời gian chọn khung: ${formatMMSS(sec)}`;
      frameSelectTimerPill.classList.toggle("low", sec <= 20);
      frameSelectTimerPill.classList.remove("expired");
    }
  }

  async function handleFrameSelectTimeout() {
    // 1. Lock UI immediately (`isFrameSelectionLocked = true`) and clamp clock to 00:00
    stopFrameSelectTimer();
    renderFrameSelectTimerPill(0);
    setFrameStudioEditingLocked(true);

    // Guard #2: Never re-trigger if timeout already handled, already off Screen 7, or /complete is already running!
    if (frameSelectTimeoutHandled) return;
    frameSelectTimeoutHandled = true;
    if (isCompleting || state.exporting || state.currentScreen !== 7) {
      console.log("[Kiosk] Frame timer hit 00:00 while already completing or off Screen 7 — UI locked only.");
      return;
    }

    try {
      // Guard #4: NEVER wipe capturedPhotos; restore per-token backup if needed
      if (state.boothToken && (!state.capturedPhotos || !state.capturedPhotos.length)) {
        restoreSessionPhotosFromStorage(state.boothToken);
      }

      // If F5 reloaded right after deadline expired, make sure frames & session photos are loaded (non-fatal catch)
      if (!state.frames || !state.frames.length) {
        try {
          await fetchFrames();
        } catch (_) {}
      }
      const existingSession = getSelectedSession();
      if ((!existingSession || !existingSession.photos || !existingSession.photos.length) && state.boothToken) {
        try {
          await fetchSessions(false);
        } catch (_) {}
      }

      // Re-check Guard #2 after awaits
      if (isCompleting || state.exporting || state.currentScreen !== 7) return;

      // Ensure a valid frame matching the chosen package is selected before auto-filling
      const reqPkgSlots = getRequiredPackageSlots();
      let frame = getSelectedFrame();
      const curSlots = frame ? ((frame.slots || []).length || Number(frame.slot_count || 0)) : 0;
      if (!frame || (reqPkgSlots > 0 && curSlots !== reqPkgSlots)) {
        const candidates = reqPkgSlots
          ? state.frames.filter((f) => ((f.slots || []).length || Number(f.slot_count || 0)) === reqPkgSlots)
          : state.frames;
        const picked = candidates.find((f) => !isFrameLocked(f)) || candidates[0] || null;
        if (picked) {
          state.selectedFrameId = picked.id;
          frame = picked;
        }
      }

      const needed = getRequiredSlotCount();
      // 2. If any slot is empty, auto-fill from capturedPhotos right away (non-blocking preview redraw)
      if (frame && getFilledSlotCount(needed) < needed) {
        ensureSmartAutoFillSlots(needed);
        renderFrames();
        renderPhotos();
        renderPreview().catch(() => {});
      } else {
        updateExportButton();
      }

      // Re-check Guard #2 right before invoking /complete
      if (isCompleting || state.exporting || state.currentScreen !== 7) return;

      const session = getSelectedSession();
      const finalFrame = getSelectedFrame();
      const finalNeeded = getRequiredSlotCount();
      const filledNow = getFilledSlotCount(finalNeeded);
      const slotMatchOk = !reqPkgSlots || finalNeeded === reqPkgSlots;

      // Guard #3: Never submit /complete if frame still lacks required photos
      if (!finalFrame || !session || !slotMatchOk || filledNow !== finalNeeded) {
        updateExportButton();
        showToast(
          `⏰ Hết giờ chọn khung (00:00) — chưa đủ ${finalNeeded} ảnh (${filledNow}/${finalNeeded}), ảnh đã chụp vẫn được giữ nguyên!`
        );
        return;
      }

      if (isFrameLocked(finalFrame)) {
        updateExportButton();
        showToast("⏰ Hết giờ chọn khung (00:00) — vui lòng hoàn tất thanh toán khung để nhận mã QR!");
        return;
      }

      // 3. Auto-call /complete when isCompleting === false and transition directly to Step 7/7 (Screen 8 QR)
      renderFrameSelectTimerPill(0, "⏳ 00:00 • Đang tự động chốt & chuyển sang mã QR...");
      showToast("⏰ Hết 1p30 chọn khung — đang tự động ghép ảnh & chuyển sang Bước 7/7 (Nhận mã QR)...");
      await submitCompleteExport({ autoTriggered: true });
    } catch (err) {
      console.error("[Kiosk] handleFrameSelectTimeout error:", err);
      updateExportButton();
    }
  }

  function syncFrameSelectCountdownTick() {
    if (state.currentScreen !== 7) {
      stopFrameSelectTimer();
      return;
    }
    const deadline = getOrCreateFrameSelectDeadline();
    const remainingMs = deadline - Date.now();
    if (remainingMs <= 0) {
      handleFrameSelectTimeout();
      return;
    }
    const remainingSec = Math.ceil(remainingMs / 1000);
    renderFrameSelectTimerPill(remainingSec);
    stopFrameSelectTimer();
    // Recursive setTimeout anchored to exact deadline so drift never accumulates
    const nextDelayMs = Math.max(200, Math.min(1000, remainingMs - (remainingSec - 1) * 1000 + 30));
    frameSelectTimerHandle = setTimeout(() => {
      frameSelectTimerHandle = null;
      syncFrameSelectCountdownTick();
    }, nextDelayMs);
  }

  function startFrameSelectTimer() {
    stopFrameSelectTimer();
    const deadline = getOrCreateFrameSelectDeadline();
    const remainingMs = deadline - Date.now();
    if (remainingMs <= 0) {
      renderFrameSelectTimerPill(0);
      setFrameStudioEditingLocked(true);
      handleFrameSelectTimeout();
      return;
    }
    frameSelectTimeoutHandled = false;
    setFrameStudioEditingLocked(false);
    syncFrameSelectCountdownTick();
  }

  // Guard #1: Recompute from exact deadline + recover iOS/Zalo paused/ended camera stream whenever returning to tab
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    if (state.currentScreen === 7) {
      syncFrameSelectCountdownTick();
    } else if (state.currentScreen === 6) {
      if (state.pkgTimerRunning || getStoredCaptureDeadline()) {
        syncCaptureCountdownTick();
      }
      if (typeof ensureCameraStreamAlive === "function") {
        ensureCameraStreamAlive("visibilitychange");
      }
    }
  });

  function buildCloudinaryThumbUrl(url, width = 400) {
    const clean = safeUrl(url);
    if (!clean || !clean.includes("res.cloudinary.com") || !clean.includes("/upload/")) return clean;
    if (clean.includes("/upload/w_")) return clean;
    return clean.replace("/upload/", `/upload/w_${width},f_auto,q_auto/`, 1);
  }

  function stopScreen5Polling() {
    if (screen5PollTimer) {
      clearTimeout(screen5PollTimer);
      screen5PollTimer = null;
    }
  }

  function scheduleScreen5Poll(pkg, delayMs = 3000) {
    stopScreen5Polling();
    if (!state.pendingOrder || state.currentScreen !== 5) return;
    screen5PollTimer = setTimeout(async () => {
      screen5PollTimer = null;
      if (!state.pendingOrder || state.currentScreen !== 5) return;
      if (!document.hidden) {
        await checkPendingSessionPayment(pkg);
      }
      if (state.pendingOrder && state.currentScreen === 5) {
        scheduleScreen5Poll(pkg, 3000);
      }
    }, delayMs);
  }

  function stopS8AutoResetTimer() {
    if (s8ResetTimer) {
      clearInterval(s8ResetTimer);
      s8ResetTimer = null;
    }
  }

  function stopBuyMorePolling() {
    if (buyMorePollTimer) {
      clearTimeout(buyMorePollTimer);
      buyMorePollTimer = null;
    }
  }

  function scheduleBuyMorePoll(delayMs = 3000) {
    stopBuyMorePolling();
    if (!state.buyMoreJobId) return;
    buyMorePollTimer = setTimeout(async () => {
      buyMorePollTimer = null;
      if (!state.buyMoreJobId) return;
      if (!document.hidden) {
        await checkBuyMorePrintStatus();
      }
      if (state.buyMoreJobId) {
        scheduleBuyMorePoll(3000);
      }
    }, delayMs);
  }

  function startS8AutoResetTimer() {
    // Auto-reset on Screen 8 is PERMANENTLY disabled: user stays on QR screen until clicking "Quay về trang chủ".
    stopS8AutoResetTimer();
    s8ResetPaused = true;
    if (s8AutoResetNote) {
      s8AutoResetNote.textContent = 'Màn hình giữ nguyên cho đến khi bạn bấm "Quay về trang chủ"';
    }
  }

  function getVisibleStepSequence(activeScreen = state.currentScreen) {
    // Screen 5 (VietQR payment) is skipped when Paid Mode is OFF (unless explicitly on Screen 5)
    const showPaymentStep = Boolean(state.pricingEnabled || activeScreen === 5);
    return showPaymentStep ? [1, 2, 3, 4, 5, 6, 7, 8] : [1, 2, 3, 4, 6, 7, 8];
  }

  function updateStepIndicatorUI(activeScreen = state.currentScreen) {
    const seq = getVisibleStepSequence(activeScreen);
    const curIdx = Math.max(0, seq.indexOf(activeScreen));
    const displayStep = curIdx + 1;
    const displayTotal = seq.length;

    if (kioskDots) {
      kioskDots.querySelectorAll(".kdot").forEach((dot) => {
        const s = Number(dot.getAttribute("data-kstep") || 1);
        const idx = seq.indexOf(s);
        const isVisible = idx !== -1;
        dot.classList.toggle("hidden", !isVisible);
        dot.classList.toggle("done", isVisible && idx < curIdx);
        dot.classList.toggle("active", isVisible && idx === curIdx);
      });
    }

    if (kioskStepLabel) {
      kioskStepLabel.textContent = `Bước ${displayStep} / ${displayTotal} • ${SCREEN_TITLES[activeScreen] || ""}`;
    }
  }

  function goToScreen(n) {
    const target = Math.max(1, Math.min(8, Number(n) || 1));
    const prev = state.currentScreen;
    console.log(`[Kiosk] goToScreen: ${prev} -> ${target}`, {
      boothToken: state.boothToken,
      pricingEnabled: state.pricingEnabled,
      captureEnded: state.captureEnded,
    });
    if (prev >= 2 && target === 1) {
      console.trace("[Kiosk] Navigated back to Screen 1 from Screen", prev);
    }

    if (target !== 5) {
      stopScreen5Polling();
    }
    if (target !== 8) {
      stopS8AutoResetTimer();
      stopS8VideoPolling();
      closeBuyMorePrintModal();
    }
    if (target > 1) {
      userNavigatedPastWelcome = true;
    }

    state.currentScreen = target;

    for (let i = 1; i <= 8; i++) {
      const el = document.getElementById(`screen-${i}`);
      if (!el) continue;
      const isTarget = i === target;
      el.classList.toggle("hidden", !isTarget);
      el.classList.toggle("active", isTarget);
    }

    updateStepIndicatorUI(target);

    if (btnWizardBack) {
      const canGoBack = target >= 2 && target <= 5 && !state.captureEnded;
      btnWizardBack.classList.toggle("hidden", !canGoBack);
    }

    if (target === 2 && customerNameInput) {
      setTimeout(() => customerNameInput.focus(), 60);
    } else if (target === 3) {
      fetchModes();
      fetchPackages();
    } else if (target === 4) {
      // Immediately render current print packages (at minimum "Không in 0đ") so Step 4 is NEVER blank
      renderPrintPackages();
      updatePackageCheckoutBar();
      fetchModes();
      fetchPrintPackages();
    } else if (target === 6) {
      setSessionPhase(SESSION_PHASE.CAPTURING);
      if (captureZeroTimeoutOverlay && !captureTimeExpired) {
        captureZeroTimeoutOverlay.classList.add("hidden");
      }
      const existingCaptureDeadline = getStoredCaptureDeadline();
      if (existingCaptureDeadline) {
        const remMs = existingCaptureDeadline - Date.now();
        state.pkgTimeLeftSec = Math.max(0, Math.ceil(remMs / 1000));
        updatePackageTimerUI();
        renderPhotos();
        if (remMs <= 0) {
          handleCaptureSessionTimeout();
        } else {
          startPackageSessionTimer();
        }
      } else {
        const pkg6 = getSelectedPackage();
        if (pkg6 && !state.pkgTimerRunning && !captureTimeExpired) {
          state.pkgTimeLeftSec = getPackageCaptureDurationSec(pkg6);
        }
        updatePackageTimerUI();
        renderPhotos();
      }
    } else if (target === 7) {
      setSessionPhase(SESSION_PHASE.SELECTING_FRAME);
      if (state.boothToken && (!state.capturedPhotos || !state.capturedPhotos.length)) {
        restoreSessionPhotosFromStorage(state.boothToken);
      }
      const reqPkgSlots = getRequiredPackageSlots();
      const curFr = getSelectedFrame();
      const curSlots = curFr ? ((curFr.slots || []).length || Number(curFr.slot_count || 0)) : 0;
      if (reqPkgSlots > 0 && (!curFr || curSlots !== reqPkgSlots)) {
        const matchFr = state.frames.find((f) => ((f.slots || []).length || Number(f.slot_count || 0)) === reqPkgSlots);
        if (matchFr) state.selectedFrameId = matchFr.id;
      }
      ensureSmartAutoFillSlots(getRequiredSlotCount());
      fetchModes();
      fetchFrames();
      renderPhotos();
      renderPreview();
      updateExportButton();
    } else if (target === 8) {
      setSessionPhase(SESSION_PHASE.DONE);
      stopFrameSelectTimer();
      setFrameStudioEditingLocked(false);
      stopS8AutoResetTimer();
      if (s8AutoResetNote) {
        s8AutoResetNote.textContent = 'Màn hình giữ nguyên cho đến khi bạn bấm "Quay về trang chủ"';
      }
    }
  }

  function syncBoothStepperUI() {
    if (boothSessionBadge) {
      if (state.boothToken) {
        boothSessionBadge.textContent = `Phiên #${state.boothToken.slice(0, 6).toUpperCase()}`;
        boothSessionBadge.classList.remove("hidden");
      } else {
        boothSessionBadge.classList.add("hidden");
      }
    }

    const locked = Boolean(
      state.captureEnded ||
        (state.boothSession && ["capture_ended", "completed"].includes(state.boothSession.status))
    );
    state.captureEnded = locked;
    if (btnWizardBack) {
      const canGoBack = state.currentScreen >= 2 && state.currentScreen <= 5 && !locked;
      btnWizardBack.classList.toggle("hidden", !canGoBack);
    }
  }

  async function resetKioskToWelcome() {
    stopScreen5Polling();
    stopFrameSelectTimer();
    setSessionPhase(SESSION_PHASE.IDLE);
    clearAllFrameSelectDeadlines();
    stopPackageSessionTimer();
    cancelActiveCaptureTasks({ lockOnly: false });
    captureTimeoutHandled = false;
    captureTimeExpired = false;
    clearAllCaptureDeadlines();
    if (captureZeroTimeoutOverlay) captureZeroTimeoutOverlay.classList.add("hidden");
    if (btnStartPkgTimer) btnStartPkgTimer.disabled = false;
    stopS8AutoResetTimer();
    closeBuyMorePrintModal();
    stopCamera();

    state.capturedPhotos = [];
    revokeAllTrackedObjectUrls();
    resetAllSlots(0);
    state.selectedFrameId = null;
    state.cameraSessionId = null;
    state.selectedSessionId = null;
    state.boothToken = null;
    state.boothSession = null;
    clearAllStoredSessionPhotos();
    state.stickers = [];
    state.selectedStickerId = null;
    state.pkgShotsTaken = 0;
    state.captureEnded = false;
    state.pendingOrder = null;
    state.s8CompletedData = null;
    state.selectedPrintPackageId = "";
    state.previewFilter = "original";
    state.footerText = "";
    state.footerColor = "auto";
    state.footerBgMode = "transparent";
    state.footerX = 0.5;
    state.footerY = 0.5;
    state.footerScale = 1.0;
    state.footerRotation = 0;
    state.footerSelected = false;
    if (footerCaptionInput) footerCaptionInput.value = "";
    if (btnClearFooterText) btnClearFooterText.classList.add("hidden");
    if (footerBgModeRow) {
      footerBgModeRow.querySelectorAll(".chip-btn").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-fbg") === "transparent");
      });
    }
    if (customerClassInput) customerClassInput.value = "";
    if (customerNameInput && state.user && state.user.name) {
      customerNameInput.value = state.user.name;
    } else if (customerNameInput) {
      customerNameInput.value = "";
    }
    if (previewFilterRow) {
      previewFilterRow.querySelectorAll(".filter-btn").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-filter") === "original");
      });
    }
    updateStickerControlsUI();
    updateSlotCropBarUI();
    userNavigatedPastWelcome = false;
    saveActiveBoothToken("");
    await initBoothSession(true);
    goToScreen(1);
  }

  // Wizard Navigation Listeners (Screens 1 <-> 2 <-> 3 <-> 4 <-> 5)
  function setButtonBusy(btn, busy, loadingLabel = "Đang xử lý...") {
    if (!btn) return;
    if (busy) {
      if (!btn.dataset.origLabel) {
        btn.dataset.origLabel = btn.textContent || "";
      }
      btn.disabled = true;
      btn.setAttribute("aria-busy", "true");
      btn.replaceChildren();
      const sp = document.createElement("span");
      sp.className = "btn-spinner";
      sp.setAttribute("aria-hidden", "true");
      btn.append(sp, document.createTextNode(loadingLabel));
    } else {
      btn.disabled = false;
      btn.removeAttribute("aria-busy");
      if (btn.dataset.origLabel) {
        btn.textContent = btn.dataset.origLabel;
        delete btn.dataset.origLabel;
      }
    }
  }

  let _ensureSessionPromise = null;
  async function ensureBoothSessionToken(forceFresh = false) {
    if (!forceFresh && state.boothToken && !state.captureEnded) {
      return state.boothToken;
    }
    if (!forceFresh && _ensureSessionPromise) {
      return _ensureSessionPromise;
    }
    const run = (async () => {
      console.log("[Kiosk] ensureBoothSessionToken: creating fresh session...", { forceFresh });
      const res = await fetchWithTimeout("/api/sessions/start", { method: "POST" }, 25000);
      if (handleAuthFailure(res.status)) return "";
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Không thể khởi tạo phiên chụp mới (HTTP ${res.status}).`);
      }
      const data = await res.json();
      if (!data.session || !data.session.session_token) {
        throw new Error("Máy chủ không trả về mã phiên chụp.");
      }
      state.boothSession = data.session;
      state.boothToken = data.session.session_token;
      state.captureEnded = false;
      state.capturedPhotos = [];
      resetAllSlots(0);
      state.selectedFrameId = null;
      state.s8CompletedData = null;
      frameSelectTimeoutHandled = false;
      captureTimeoutHandled = false;
      captureTimeExpired = false;
      isCompleting = false;
      isCapturing = false;
      state.exporting = false;
      state.capturing = false;
      setFrameStudioEditingLocked(false);
      clearAllStoredSessionPhotos();
      clearAllFrameSelectDeadlines();
      clearAllCaptureDeadlines();
      if (captureZeroTimeoutOverlay) captureZeroTimeoutOverlay.classList.add("hidden");
      if (btnStartPkgTimer) btnStartPkgTimer.disabled = false;
      saveActiveBoothToken(state.boothToken);
      state.cameraSessionId = data.session.photo_folder_id || null;
      state.selectedSessionId = data.session.photo_folder_id || null;
      syncBoothStepperUI();
      console.log("[Kiosk] ensureBoothSessionToken: ready", state.boothToken);
      return state.boothToken;
    })();
    _ensureSessionPromise = run;
    try {
      return await run;
    } finally {
      if (_ensureSessionPromise === run) _ensureSessionPromise = null;
    }
  }

  if (btnWizardBack) {
    btnWizardBack.addEventListener("click", (e) => {
      e.preventDefault();
      if (state.captureEnded) return;
      if (state.currentScreen === 5) {
        stopScreen5Polling();
        state.pendingOrder = null;
        goToScreen(4);
      } else if (state.currentScreen > 1 && state.currentScreen <= 4) {
        goToScreen(state.currentScreen - 1);
      }
    });
  }

  let startingKiosk = false;
  if (btnStartKiosk) {
    btnStartKiosk.addEventListener("click", async (e) => {
      e.preventDefault();
      if (startingKiosk) return;
      startingKiosk = true;
      // Mark immediately so any in-flight background initBoothSession(false) NEVER yanks user back to Screen 1!
      userNavigatedPastWelcome = true;
      setButtonBusy(btnStartKiosk, true, "Đang khởi tạo phiên...");
      try {
        await Promise.all([
          ensureBoothSessionToken(!state.boothToken || state.captureEnded),
          fetchModes(),
        ]);
        goToScreen(2);
      } catch (err) {
        const msg = err && err.name === "AbortError"
          ? "Kết nối máy chủ bị chậm, vui lòng bấm thử lại!"
          : (err && err.message) || "Không thể bắt đầu phiên chụp.";
        showToast("❌ " + msg);
      } finally {
        startingKiosk = false;
        setButtonBusy(btnStartKiosk, false);
      }
    });
  }

  if (btnScreen2Back) {
    btnScreen2Back.addEventListener("click", (e) => {
      e.preventDefault();
      goToScreen(1);
    });
  }
  if (btnScreen2Next) {
    btnScreen2Next.addEventListener("click", (e) => {
      e.preventDefault();
      const custName = customerNameInput ? customerNameInput.value.trim() : "";
      const custClass = customerClassInput ? customerClassInput.value.trim() : "";
      if (!custName) {
        showToast("⚠️ Vui lòng nhập Tên nhóm / Họ tên đại diện!");
        if (customerNameInput) customerNameInput.focus();
        return;
      }
      if (!custClass) {
        showToast("⚠️ Vui lòng nhập Lớp / CLB (VD: DH15SNV1)!");
        if (customerClassInput) customerClassInput.focus();
        return;
      }
      goToScreen(3);
    });
  }

  if (btnScreen3Back) {
    btnScreen3Back.addEventListener("click", (e) => {
      e.preventDefault();
      goToScreen(2);
    });
  }
  if (btnScreen3Next) {
    btnScreen3Next.addEventListener("click", (e) => {
      e.preventDefault();
      const pkg = getSelectedPackage();
      if (!pkg) {
        showToast("⚠️ Vui lòng chọn một gói chụp trước!");
        return;
      }
      goToScreen(4);
    });
  }

  if (btnScreen4Back) {
    btnScreen4Back.addEventListener("click", (e) => {
      e.preventDefault();
      goToScreen(3);
    });
  }
  if (btnScreen5Back) {
    btnScreen5Back.addEventListener("click", (e) => {
      e.preventDefault();
      stopScreen5Polling();
      state.pendingOrder = null;
      goToScreen(4);
    });
  }

  if (btnScreen5CopyCode) {
    btnScreen5CopyCode.addEventListener("click", async () => {
      const code = screen5OrderCode ? screen5OrderCode.textContent.trim() : "";
      if (!code) return;
      try {
        await navigator.clipboard.writeText(code);
        showToast(`📋 Đã copy nội dung chuyển khoản: ${code}`);
      } catch (_) {
        showToast(`Nội dung CK: ${code}`);
      }
    });
  }

  if (btnScreen5RetryPoll) {
    btnScreen5RetryPoll.addEventListener("click", () => {
      if (!state.pendingOrder || state.currentScreen !== 5) return;
      const matchedPkg = state.packages.find((p) => p.id === state.pendingOrder.package_id) || getSelectedPackage();
      screen5PollFailCount = 0;
      btnScreen5RetryPoll.classList.add("hidden");
      if (screen5StatusPill) screen5StatusPill.textContent = "⏳ Đang kiểm tra lại trạng thái thanh toán...";
      checkPendingSessionPayment(matchedPkg);
      scheduleScreen5Poll(matchedPkg, 3000);
    });
  }

  async function initBoothSession(forceNew = false) {
    // CRITICAL: If user already started navigating (Screen 2/3/4+), NEVER hijack state or jump back to Screen 1!
    if (!forceNew && (userNavigatedPastWelcome || state.currentScreen > 1)) {
      console.log("[Kiosk] initBoothSession skipped: user already at Screen", state.currentScreen);
      return;
    }
    stopFrameSelectTimer();
    stopScreen5Polling();
    state.captureEnded = false;
    state.autoShooting = false;

    const params = new URLSearchParams(window.location.search);
    const urlBooth = !forceNew ? ((params.get("booth") || "").trim() || loadStoredBoothToken()) : "";

    try {
      if (urlBooth) {
        const res = await fetchWithTimeout(`/api/sessions/${encodeURIComponent(urlBooth)}`, { cache: "no-store" }, 25000);
        if (!forceNew && (userNavigatedPastWelcome || state.currentScreen > 1)) {
          console.log("[Kiosk] initBoothSession aborted after fetch: user already at Screen", state.currentScreen);
          return;
        }
        if (res.ok) {
          const data = await res.json();
          if (!forceNew && (userNavigatedPastWelcome || state.currentScreen > 1)) return;
          state.boothSession = data.session;
          state.boothToken = data.session.session_token;
          saveActiveBoothToken(state.boothToken);
          state.cameraSessionId = data.session.photo_folder_id || null;
          if (data.session.photo_folder_id) {
            state.selectedSessionId = data.session.photo_folder_id;
          }
          restoreSessionPhotosFromStorage(data.session.session_token);
          if (data.session.customer_name && customerNameInput && !customerNameInput.value.trim()) {
            customerNameInput.value = data.session.customer_name;
          }
          if (data.session.customer_class && customerClassInput && !customerClassInput.value.trim()) {
            customerClassInput.value = data.session.customer_class;
          }
          if (data.package) {
            applySelectedPackage(data.package, false);
          }
          if (data.print_package) {
            state.selectedPrintPackageId = data.print_package.id;
            renderPrintPackages();
            updatePackageCheckoutBar();
          }
          await fetchSessions(false);
          if (!forceNew && (userNavigatedPastWelcome || state.currentScreen > 1)) return;
          const st = data.session.status || "created";
          if (st === "completed") {
            state.captureEnded = true;
            stopCamera();
            syncBoothStepperUI();
            try {
              const exRes = await fetchWithTimeout(`/api/exports/${encodeURIComponent(state.boothToken)}`, { cache: "no-store" }, 25000);
              if (exRes.ok) {
                const exData = await exRes.json();
                showScreen8WithData(exData);
                goToScreen(8);
              } else if (exRes.status === 404 || exRes.status === 410) {
                saveActiveBoothToken("");
                if (state.currentScreen <= 1) goToScreen(1);
              } else {
                // Keep user on Screen 8 with fallback data instead of kicking to Step 1 on transient 5xx
                showScreen8WithData({
                  session_token: state.boothToken,
                  session_code: data.session.session_code || "",
                  image_url: `/api/exports/${encodeURIComponent(state.boothToken)}/image`,
                  download_url: `/api/exports/${encodeURIComponent(state.boothToken)}/download`,
                  qr_url: `${window.location.origin}/d/${encodeURIComponent(state.boothToken)}`,
                  print_job: data.print_job || null,
                });
                goToScreen(8);
              }
            } catch (_) {
              showScreen8WithData({
                session_token: state.boothToken,
                session_code: data.session.session_code || "",
                image_url: `/api/exports/${encodeURIComponent(state.boothToken)}/image`,
                download_url: `/api/exports/${encodeURIComponent(state.boothToken)}/download`,
                qr_url: `${window.location.origin}/d/${encodeURIComponent(state.boothToken)}`,
                print_job: data.print_job || null,
              });
              goToScreen(8);
            }
          } else if (st === "capture_ended") {
            state.captureEnded = true;
            stopCamera();
            if (!state.frames || !state.frames.length) {
              await fetchFrames();
            }
            syncBoothStepperUI();
            goToScreen(7);
            startFrameSelectTimer();
          } else if (st === "paid" || st === "capturing") {
            syncBoothStepperUI();
            goToScreen(6);
          } else if (st === "package_selected" && data.order && data.payment && data.package) {
            syncBoothStepperUI();
            const label = data.print_package
              ? `${data.package.name} + ${data.print_package.name}`
              : data.package.name;
            openScreen5Vietqr(data.package, data.order, data.payment, label);
          } else {
            syncBoothStepperUI();
            if (state.currentScreen <= 1) goToScreen(1);
          }
          showToast(`🎫 Đã khôi phục phiên chụp #${state.boothToken.slice(0, 6).toUpperCase()}!`);
          return;
        } else if (res.status === 404 || res.status === 403) {
          saveActiveBoothToken("");
        }
      }

      if (!forceNew && (userNavigatedPastWelcome || state.currentScreen > 1)) return;
      const res = await fetchWithTimeout("/api/sessions/start", { method: "POST" }, 25000);
      if (handleAuthFailure(res.status)) return;
      if (!forceNew && (userNavigatedPastWelcome || state.currentScreen > 1)) return;
      if (res.ok) {
        const data = await res.json();
        state.boothSession = data.session;
        state.boothToken = data.session.session_token;
        saveActiveBoothToken(state.boothToken);
        state.cameraSessionId = data.session.photo_folder_id || null;
        syncBoothStepperUI();
        if (state.currentScreen <= 1) goToScreen(1);
      }
    } catch (e) {
      console.error("[Kiosk] initBoothSession error:", e);
      syncBoothStepperUI();
      if (state.currentScreen <= 1) goToScreen(1);
    }
  }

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

  async function fetchModes() {
    try {
      const res = await fetchWithTimeout(
        `/api/modes?_t=${Date.now()}`,
        { cache: "no-store", headers: { "Cache-Control": "no-store" } },
        25000
      );
      if (!res.ok) return;
      const data = await res.json();
      const rawPricing =
        data.pricing_enabled !== undefined
          ? data.pricing_enabled
          : data.paid_mode !== undefined
            ? data.paid_mode
            : true;
      state.pricingEnabled = parseStrictBool(rawPricing, state.pricingEnabled);
      state.freeWatermarkEnabled = parseStrictBool(data.free_watermark_enabled, state.freeWatermarkEnabled);
      persistLastValidModes();
      state.unlockedFrameIds = new Set(data.unlocked_frame_ids || []);
      state.unlockedPackageIds = new Set(data.unlocked_package_ids || []);
      renderPackages();
      renderPrintPackages();
      updatePackageCheckoutBar();
      updateStepIndicatorUI(state.currentScreen);
      renderFrames();
      updateExportButton();
      renderPreview();
    } catch (_) {}
  }

  // ---------- 6 Shoot Packages & Synced Dynamic Capture Countdown Timers ----------
  let pkgTimerHandle = null;
  let perShotCountdownCancel = null;
  let captureTimeoutHandled = false;
  let captureTimeExpired = false;
  let isCapturing = false;

  function formatMMSS(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function getSelectedPackage() {
    return state.packages.find((p) => p.id === state.selectedPackageId) || state.packages[0] || null;
  }

  function getSelectedPrintPackage() {
    if (!state.selectedPrintPackageId) return null;
    return state.printPackages.find((p) => p.id === state.selectedPrintPackageId) || null;
  }

  function getPrintPackageEffectivePrice(pp) {
    if (!pp || !state.pricingEnabled) return 0;
    if (pp.effective_price !== undefined) return Math.max(0, Number(pp.effective_price || 0));
    return Math.max(0, Number(pp.price || 0));
  }

  function updatePackageCheckoutBar() {
    const pkg = getSelectedPackage();
    const pp = getSelectedPrintPackage();
    const shootEff = getPackageEffectivePrice(pkg);
    const printEff = getPrintPackageEffectivePrice(pp);
    const total = shootEff + printEff;

    if (activePrintPackagePill) {
      if (!pp) {
        activePrintPackagePill.textContent = "Không in (0đ)";
      } else if (!state.pricingEnabled || printEff <= 0) {
        activePrintPackagePill.textContent = `${pp.name} • FREE`;
      } else {
        activePrintPackagePill.textContent = `${pp.name} • +${printEff.toLocaleString("vi-VN")}đ`;
      }
    }

    if (packageCheckoutBreakdown && pkg) {
      const shootTxt = !state.pricingEnabled || shootEff <= 0
        ? `${pkg.name}: FREE`
        : `${pkg.name}: ${shootEff.toLocaleString("vi-VN")}đ`;
      if (pp) {
        const printTxt = !state.pricingEnabled || printEff <= 0
          ? `${pp.name}: FREE`
          : `${pp.name}: ${printEff.toLocaleString("vi-VN")}đ`;
        packageCheckoutBreakdown.textContent = `${shootTxt}  +  ${printTxt}`;
      } else {
        packageCheckoutBreakdown.textContent = `${shootTxt}  (Chỉ lấy file mềm + QR)`;
      }
    }

    if (packageCheckoutTotal) {
      packageCheckoutTotal.textContent = !state.pricingEnabled || total <= 0
        ? "Tổng cộng: FREE (0đ)"
        : `Tổng cộng: ${total.toLocaleString("vi-VN")}đ`;
    }

    if (btnConfirmPackageAndPay) {
      if (!state.pricingEnabled || total <= 0) {
        btnConfirmPackageAndPay.textContent = "🚀 Xác nhận gói & Chụp ngay →";
      } else {
        btnConfirmPackageAndPay.textContent = `💳 Thanh toán ${total.toLocaleString("vi-VN")}đ & Bắt đầu chụp →`;
      }
    }
  }

  function getPackageEffectivePrice(pkg) {
    if (!pkg || !state.pricingEnabled) return 0;
    if (pkg.effective_price !== undefined) return Math.max(0, Number(pkg.effective_price || 0));
    return Math.max(0, Number(pkg.price || 0));
  }

  function isPackageLocked(pkg) {
    if (!state.pricingEnabled || !pkg) return false;
    const eff = getPackageEffectivePrice(pkg);
    if (eff <= 0) return false;
    return !state.unlockedPackageIds.has(pkg.id);
  }

  function cancelPerShotCountdown() {
    if (typeof perShotCountdownCancel === "function") {
      const fn = perShotCountdownCancel;
      perShotCountdownCancel = null;
      try {
        fn();
      } catch (_) {}
    }
    if (cameraCountdown) cameraCountdown.classList.add("hidden");
  }

  function stopPackageSessionTimer() {
    if (pkgTimerHandle) {
      clearTimeout(pkgTimerHandle);
      pkgTimerHandle = null;
    }
    state.pkgTimerRunning = false;
    if (btnStartPkgTimer && !captureTimeExpired) {
      btnStartPkgTimer.textContent = "▶ Bắt đầu";
    }
  }

  function cancelActiveCaptureTasks({ lockOnly = true } = {}) {
    stopPackageSessionTimer();
    cancelPerShotCountdown();
    state.autoShooting = false;
    isCapturing = false;
    state.capturing = false;
    if (shotReviewOverlay) shotReviewOverlay.classList.add("hidden");
    if (lockOnly) {
      captureTimeExpired = true;
      state.captureEnded = true;
      if (btnStartPkgTimer) {
        btnStartPkgTimer.disabled = true;
        btnStartPkgTimer.textContent = "🔒 Hết giờ";
      }
      if (btnCapture) btnCapture.disabled = true;
      if (btnAutoShoot) {
        btnAutoShoot.disabled = true;
        btnAutoShoot.textContent = "🎬 Chụp tự động đủ gói";
      }
    }
  }

  function getEffectiveTargetShotCount() {
    const pkg = getSelectedPackage();
    const pkgShots = Math.max(0, Number((pkg && (pkg.shot_count || pkg.shots)) || 0));
    const chosen = Math.max(6, Number(state.targetShotCount || 6));
    return Math.max(chosen, pkgShots);
  }

  function syncTimerRowUI() {
    if (!timerRow) return;
    const secStr = String(Number(state.timerSeconds ?? 5));
    timerRow.querySelectorAll(".chip-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-timer") === secStr);
    });
  }

  function syncShotCountRowUI() {
    if (shotCountRow) {
      const target = getEffectiveTargetShotCount();
      const snapped = target >= 10 ? "10" : target >= 8 ? "8" : "6";
      shotCountRow.querySelectorAll(".chip-btn").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-shots") === snapped);
      });
    }
    if (btnAutoShoot && !state.autoShooting) {
      btnAutoShoot.textContent = `🎬 Chụp tự động (${getEffectiveTargetShotCount()} tấm)`;
    }
  }

  function ensureCaptureDurationHeadroom() {
    // If session capture timer hasn't started yet, ensure enough time for selected shot count & countdown
    if (state.pkgTimerRunning || captureTimeExpired) return;
    const pkg = getSelectedPackage();
    const baseDur = pkg ? getPackageCaptureDurationSec(pkg) : 90;
    const targetShots = getEffectiveTargetShotCount();
    const perShot = Math.max(2, Number(state.timerSeconds || 5));
    const neededSec = Math.min(360, targetShots * (perShot + 3) + 25);
    state.pkgTimeLeftSec = Math.max(baseDur, neededSec);
  }

  function updateRetakeButtonState() {
    if (!btnRetakeLastShot) return;
    const session = getSelectedSession();
    const count = Math.max(
      (state.capturedPhotos || []).length,
      session && Array.isArray(session.photos) ? session.photos.length : 0
    );
    btnRetakeLastShot.disabled = count <= 0 || isCapturing || state.capturing || state.captureEnded || captureTimeExpired;
  }

  function updatePackageTimerUI() {
    const pkg = getSelectedPackage();
    const durSec = pkg ? getPackageCaptureDurationSec(pkg) : 90;
    const targetShots = getEffectiveTargetShotCount();
    const curTimer = Math.max(0, Number(state.timerSeconds ?? 5));
    if (pkgTimerName && pkg) pkgTimerName.textContent = pkg.name;
    if (pkgShotsProgress) pkgShotsProgress.textContent = `Đã chụp: ${state.pkgShotsTaken} / ${targetShots} tấm`;
    if (pkgPerShotPill) pkgPerShotPill.textContent = curTimer > 0 ? `⏳ ${curTimer}s / tấm` : "⚡ Chụp ngay";
    if (pkgDurationClock) {
      pkgDurationClock.textContent = formatMMSS(state.pkgTimeLeftSec);
      pkgDurationClock.classList.toggle("low", state.pkgTimeLeftSec <= 15 && state.pkgTimeLeftSec > 0);
      pkgDurationClock.classList.toggle("done", state.pkgTimeLeftSec <= 0);
    }
    if (activePackagePill && pkg) {
      activePackagePill.textContent = `${pkg.name} • ${targetShots} tấm • ${curTimer}s/tấm`;
    }
    syncTimerRowUI();
    syncShotCountRowUI();
    updateRetakeButtonState();
  }

  async function handleCaptureSessionTimeout() {
    // 1. Immediately cancel total timer, per-shot countdown (Xs/tấm), camera loop & lock start/shutter buttons (ZERO ghost shots!)
    state.pkgTimeLeftSec = 0;
    cancelActiveCaptureTasks({ lockOnly: true });
    updatePackageTimerUI();

    if (captureTimeoutHandled || state.currentScreen !== 6) return;
    captureTimeoutHandled = true;

    playCountdownBeep(true);
    const pkg = getSelectedPackage();

    // 2. Check real captured photos count (restore per-token sessionStorage backup if needed; NEVER wipe capturedPhotos!)
    if (state.boothToken && (!state.capturedPhotos || !state.capturedPhotos.length)) {
      restoreSessionPhotosFromStorage(state.boothToken);
    }
    const curSession = getSelectedSession();
    const totalCaptured = Math.max(
      (state.capturedPhotos || []).length,
      curSession && Array.isArray(curSession.photos) ? curSession.photos.length : 0
    );

    // 3a. If >= 1 photo captured (full, extra, or partial) -> automatically advance straight to Step 6/7 (Chọn Khung & Filter)
    if (totalCaptured > 0) {
      showToast(
        `⏰ Đã hết thời gian chụp (${formatMMSS(getPackageCaptureDurationSec(pkg))}) — tự động chuyển sang Bước 6/7 với ${totalCaptured} ảnh đã chụp!`
      );
      await proceedFromCameraToFrameStudio({ autoTriggered: true });
      return;
    }

    // 3b. If 0 photos captured -> NEVER jump to empty Step 6/7; stop camera & show clear restart / home prompt
    stopCamera();
    if (captureZeroTimeoutOverlay) {
      captureZeroTimeoutOverlay.classList.remove("hidden");
    }
    showToast("⏰ Đã hết thời gian chụp và chưa có ảnh nào — bấm Bắt đầu lại hoặc Về trang chủ.");
  }

  function syncCaptureCountdownTick() {
    if (state.currentScreen !== 6) {
      stopPackageSessionTimer();
      return;
    }
    const pkg = getSelectedPackage();
    const deadline = getOrCreateCaptureDeadline(pkg);
    const remainingMs = deadline - Date.now();
    if (remainingMs <= 0) {
      handleCaptureSessionTimeout();
      return;
    }
    const remainingSec = Math.ceil(remainingMs / 1000);
    state.pkgTimeLeftSec = remainingSec;
    updatePackageTimerUI();
    if (pkgTimerHandle) {
      clearTimeout(pkgTimerHandle);
      pkgTimerHandle = null;
    }
    const nextDelayMs = Math.max(200, Math.min(1000, remainingMs - (remainingSec - 1) * 1000 + 30));
    pkgTimerHandle = setTimeout(() => {
      pkgTimerHandle = null;
      syncCaptureCountdownTick();
    }, nextDelayMs);
  }

  function startPackageSessionTimer() {
    const pkg = getSelectedPackage();
    if (!pkg || captureTimeExpired || state.captureEnded) return;
    if (pkgTimerHandle) return;
    const deadline = getOrCreateCaptureDeadline(pkg);
    const remainingMs = deadline - Date.now();
    if (remainingMs <= 0) {
      handleCaptureSessionTimeout();
      return;
    }
    captureTimeoutHandled = false;
    state.pkgTimerRunning = true;
    if (btnStartPkgTimer) {
      btnStartPkgTimer.disabled = false;
      btnStartPkgTimer.textContent = "⏸ Đang đếm";
    }
    syncCaptureCountdownTick();
  }

  function getRequiredPackageSlots() {
    const pkg = getSelectedPackage();
    const n = Number((pkg && (pkg.required_slots || pkg.shot_count || pkg.shots)) || 0);
    return Number.isFinite(n) && n > 0 ? n : 0;
  }

  function countMatchingFramesForSlots(slotCount) {
    const req = Number(slotCount || 0);
    if (!req) return state.frames.length;
    if (Array.isArray(state.frames) && state.frames.length > 0) {
      return state.frames.filter((f) => ((f.slots || []).length || Number(f.slot_count || 0)) === req).length;
    }
    const pkg = state.packages.find((p) => Number(p.shot_count || p.shots || 0) === req);
    if (pkg && pkg.matching_frame_count !== undefined) return Number(pkg.matching_frame_count || 0);
    return 0;
  }

  function applySelectedPackage(pkg, notify = false, forceReset = false) {
    if (!pkg) return false;
    const prevPkg = state.packages.find((p) => p.id === state.selectedPackageId) || null;
    const prevSlots = Number((prevPkg && (prevPkg.shot_count || prevPkg.shots)) || 0);
    const nextSlots = Number(pkg.shot_count || pkg.shots || 0);
    const slotsChanged = Boolean(prevSlots && nextSlots && prevSlots !== nextSlots);

    if (slotsChanged && !forceReset) {
      const curSess = getSelectedSession();
      const capturedCnt = curSess && Array.isArray(curSess.photos) ? curSess.photos.length : 0;
      if (capturedCnt > 0) {
        const ok = window.confirm(
          `Đổi từ gói ${prevSlots} ảnh sang gói ${nextSlots} ảnh sẽ đặt lại ${capturedCnt} ảnh đã chụp và mẫu khung hiện tại. Bạn có chắc muốn đổi gói không?`
        );
        if (!ok) return false;
      }
    }

    state.selectedPackageId = pkg.id;
    stopPackageSessionTimer();
    const pkgDurSec = getPackageCaptureDurationSec(pkg);
    state.pkgTimeLeftSec = pkgDurSec;
    state.pkgShotsTaken = 0;

    if (slotsChanged) {
      state.selectedFrameId = null;
      state.capturedPhotos = [];
      resetAllSlots(0);
      clearAllStoredSessionPhotos();
      clearAllCaptureDeadlines();
      captureTimeoutHandled = false;
      captureTimeExpired = false;
      if (btnStartPkgTimer) btnStartPkgTimer.disabled = false;
    }

    // Default flexible per-shot countdown to 5s (user can switch 3s / 5s / 7s / Ngay anytime)
    // Default shot count to >= 6 shots (6 / 8 / 10) so customers always have extra photos to pick from!
    const pkgShotsNum = Math.max(1, Number(pkg.shot_count || pkg.shots || 4));
    state.targetShotCount = pkgShotsNum >= 10 ? 10 : pkgShotsNum >= 8 ? 8 : 6;
    state.timerSeconds = 5;
    ensureCaptureDurationHeadroom();
    syncTimerRowUI();
    syncShotCountRowUI();

    updatePackageTimerUI();
    renderPackages();
    renderFrames();
    renderPhotos();
    updatePackageCheckoutBar();
    if (notify) {
      showToast(`📦 Đã chọn ${pkg.name} — Mặc định chụp ${getEffectiveTargetShotCount()} tấm (${state.timerSeconds}s/tấm) để chọn ảnh đẹp!`);
    }
    return true;
  }

  if (btnStartPkgTimer) {
    btnStartPkgTimer.addEventListener("click", (e) => {
      e.preventDefault();
      if (captureTimeExpired || state.captureEnded) return;
      if (state.pkgTimerRunning) {
        stopPackageSessionTimer();
      } else {
        startPackageSessionTimer();
      }
    });
  }

  if (btnResetPkgTimer) {
    btnResetPkgTimer.addEventListener("click", (e) => {
      e.preventDefault();
      if (captureTimeExpired || state.captureEnded) return;
      const pkg = getSelectedPackage();
      if (!pkg) return;
      stopPackageSessionTimer();
      clearAllCaptureDeadlines();
      const durSec = getPackageCaptureDurationSec(pkg);
      state.pkgTimeLeftSec = durSec;
      state.pkgShotsTaken = 0;
      updatePackageTimerUI();
      showToast(`↺ Đã đặt lại đồng hồ về ${formatMMSS(durSec)}`);
    });
  }

  if (btnCaptureTimeoutRestart) {
    btnCaptureTimeoutRestart.addEventListener("click", async (e) => {
      e.preventDefault();
      const pkg = getSelectedPackage();
      clearAllCaptureDeadlines();
      captureTimeoutHandled = false;
      captureTimeExpired = false;
      state.captureEnded = false;
      isCapturing = false;
      state.capturing = false;
      state.pkgShotsTaken = 0;
      state.pkgTimeLeftSec = getPackageCaptureDurationSec(pkg);
      if (captureZeroTimeoutOverlay) captureZeroTimeoutOverlay.classList.add("hidden");
      if (btnStartPkgTimer) {
        btnStartPkgTimer.disabled = false;
        btnStartPkgTimer.textContent = "▶ Bắt đầu";
      }
      updatePackageTimerUI();
      syncBoothStepperUI();
      await startCamera();
    });
  }

  if (btnCaptureTimeoutHome) {
    btnCaptureTimeoutHome.addEventListener("click", async (e) => {
      e.preventDefault();
      if (captureZeroTimeoutOverlay) captureZeroTimeoutOverlay.classList.add("hidden");
      await resetKioskToWelcome();
    });
  }

  async function fetchPackages() {
    try {
      const res = await fetchWithTimeout(
        `/api/packages?_t=${Date.now()}`,
        { cache: "no-store", headers: { "Cache-Control": "no-store" } },
        25000
      );
      if (!res.ok) return;
      const data = await res.json();
      state.packages = data.packages || [];
      if (data.pricing_enabled !== undefined) {
        state.pricingEnabled = parseStrictBool(data.pricing_enabled, true);
      }
      if (Array.isArray(data.unlocked_package_ids)) {
        state.unlockedPackageIds = new Set(data.unlocked_package_ids);
      }
      const existing = state.packages.find((p) => p.id === state.selectedPackageId);
      const isAvailable = (p) => {
        if (!p) return false;
        const cnt = p.matching_frame_count !== undefined
          ? Number(p.matching_frame_count)
          : countMatchingFramesForSlots(p.shot_count || p.shots);
        return cnt > 0;
      };
      if ((!existing || !isAvailable(existing)) && state.packages.length) {
        // Default select Gói Chuẩn (4 ảnh) or first package that has >= 1 matching frame
        const availablePkgs = state.packages.filter(isAvailable);
        const defPkg =
          availablePkgs.find((p) => p.id === "pkg_standard") ||
          availablePkgs[0] ||
          state.packages[0];
        applySelectedPackage(defPkg, false, true);
      } else if (existing) {
        // Keep user's flexible 3s / 5s / 7s countdown & 6 / 8 / 10 shot target intact while syncing duration headroom
        ensureCaptureDurationHeadroom();
        updatePackageTimerUI();
        renderPackages();
      }
      updatePackageCheckoutBar();
    } catch (e) {
      console.error(e);
    }
  }

  async function fetchPrintPackages(retryCount = 0) {
    try {
      const res = await fetchWithTimeout(
        `/api/print-packages?_t=${Date.now()}`,
        { cache: "no-store", headers: { "Cache-Control": "no-store" } },
        25000
      );
      if (!res.ok) {
        if (retryCount < 1 && res.status >= 500) {
          await new Promise((r) => setTimeout(r, 800));
          return fetchPrintPackages(retryCount + 1);
        }
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      state.printPackages = Array.isArray(data.print_packages) ? data.print_packages : [];
      if (data.pricing_enabled !== undefined) {
        state.pricingEnabled = parseStrictBool(data.pricing_enabled, true);
      }
      if (
        state.selectedPrintPackageId &&
        !state.printPackages.some((p) => p.id === state.selectedPrintPackageId)
      ) {
        state.selectedPrintPackageId = "";
      }
      state.printPackagesLoadFailed = false;
    } catch (e) {
      if (retryCount < 1) {
        await new Promise((r) => setTimeout(r, 800));
        return fetchPrintPackages(retryCount + 1);
      }
      state.printPackagesLoadFailed = true;
      console.warn("[Step4] fetchPrintPackages failed:", e);
    } finally {
      renderPrintPackages();
      updatePackageCheckoutBar();
    }
  }

  function renderPrintPackages() {
    if (!printPackageGrid) return;
    printPackageGrid.replaceChildren();

    // Option 0: No printing (Soft copy + QR only)
    const noneCard = document.createElement("button");
    noneCard.type = "button";
    noneCard.className = "print-pkg-card" + (!state.selectedPrintPackageId ? " active" : "");
    const noneTop = document.createElement("div");
    noneTop.className = "package-card-top";
    const noneTitle = document.createElement("div");
    noneTitle.className = "package-card-title";
    noneTitle.textContent = "📱 Không in (Chỉ file mềm & QR)";
    const noneBadge = document.createElement("span");
    noneBadge.className = "frame-price-badge unlocked";
    noneBadge.textContent = "0đ";
    noneTop.append(noneTitle, noneBadge);
    const noneDesc = document.createElement("div");
    noneDesc.className = "package-card-desc";
    noneDesc.textContent = "Tải ảnh gốc siêu nét + Video kỷ niệm qua QR (có thể mua thêm bản in sau)";
    noneCard.append(noneTop, noneDesc);
    noneCard.addEventListener("click", (e) => {
      e.preventDefault();
      if (state.captureEnded) return;
      state.selectedPrintPackageId = "";
      renderPrintPackages();
      updatePackageCheckoutBar();
    });
    printPackageGrid.appendChild(noneCard);

    if (!state.printPackages.length && state.printPackagesLoadFailed) {
      const retryCard = document.createElement("button");
      retryCard.type = "button";
      retryCard.className = "print-pkg-card";
      const rTop = document.createElement("div");
      rTop.className = "package-card-top";
      const rTitle = document.createElement("div");
      rTitle.className = "package-card-title";
      rTitle.textContent = "🔄 Tải lại danh sách gói in";
      rTop.appendChild(rTitle);
      const rDesc = document.createElement("div");
      rDesc.className = "package-card-desc";
      rDesc.textContent = "Mạng vừa chập chờn — bấm để tải lại các gói in ảnh cứng.";
      retryCard.append(rTop, rDesc);
      retryCard.addEventListener("click", (e) => {
        e.preventDefault();
        state.printPackagesLoadFailed = false;
        fetchPrintPackages(0);
      });
      printPackageGrid.appendChild(retryCard);
      return;
    }

    state.printPackages.forEach((pp) => {
      const isSelected = state.selectedPrintPackageId === pp.id;
      const eff = getPrintPackageEffectivePrice(pp);
      const card = document.createElement("button");
      card.type = "button";
      card.className = "print-pkg-card" + (isSelected ? " active" : "");

      const topRow = document.createElement("div");
      topRow.className = "package-card-top";
      const title = document.createElement("div");
      title.className = "package-card-title";
      title.textContent = `🖨️ ${pp.name}`;
      const badge = document.createElement("span");
      if (!state.pricingEnabled || eff <= 0) {
        badge.className = "frame-price-badge unlocked";
        badge.textContent = "✨ FREE";
      } else {
        badge.className = "frame-price-badge paid";
        badge.textContent = `+${eff.toLocaleString("vi-VN")}đ`;
      }
      topRow.append(title, badge);

      const desc = document.createElement("div");
      desc.className = "package-card-desc";
      desc.textContent = pp.description || `In ${pp.copies} bản ảnh giấy siêu nét lấy tại quầy`;

      card.append(topRow, desc);
      card.addEventListener("click", (e) => {
        e.preventDefault();
        if (state.captureEnded) return;
        state.selectedPrintPackageId = pp.id;
        renderPrintPackages();
        updatePackageCheckoutBar();
      });
      printPackageGrid.appendChild(card);
    });
  }

  function renderPackages() {
    packageGrid.replaceChildren();
    if (!state.packages.length) return;

    state.packages.forEach((pkg) => {
      const isSelected = pkg.id === state.selectedPackageId;
      const locked = isPackageLocked(pkg);
      const effPrice = getPackageEffectivePrice(pkg);
      const reqSlots = Number(pkg.shot_count || pkg.shots || 0);
      const matchCount = pkg.matching_frame_count !== undefined
        ? Number(pkg.matching_frame_count)
        : countMatchingFramesForSlots(reqSlots);
      const hasMatchingFrames = matchCount > 0;

      const card = document.createElement("button");
      card.type = "button";
      card.disabled = !hasMatchingFrames;
      card.className =
        "package-card" +
        (isSelected && hasMatchingFrames ? " active" : "") +
        (!hasMatchingFrames ? " pkg-unavailable" : "");

      const topRow = document.createElement("div");
      topRow.className = "package-card-top";

      const title = document.createElement("div");
      title.className = "package-card-title";
      title.textContent = pkg.name;

      const badge = document.createElement("span");
      if (!hasMatchingFrames) {
        badge.className = "frame-price-badge paid";
        badge.textContent = `⚠️ Chưa có khung ${reqSlots} ô`;
      } else if (!state.pricingEnabled || effPrice <= 0) {
        badge.className = "frame-price-badge unlocked";
        badge.textContent = "✨ FREE";
      } else if (!locked) {
        badge.className = "frame-price-badge unlocked";
        badge.textContent = `✅ ${effPrice.toLocaleString("vi-VN")}đ`;
      } else {
        badge.className = "frame-price-badge paid";
        badge.textContent = `${effPrice.toLocaleString("vi-VN")}đ`;
      }

      topRow.append(title, badge);

      const specs = document.createElement("div");
      specs.className = "package-specs";
      const spShots = document.createElement("span");
      spShots.className = "pkg-spec-pill";
      spShots.textContent = `📷 ${pkg.shot_count} ảnh`;
      const spDur = document.createElement("span");
      spDur.className = "pkg-spec-pill";
      spDur.textContent = `⏱️ ${formatMMSS(pkg.shoot_duration_sec)}`;
      const spCd = document.createElement("span");
      spCd.className = "pkg-spec-pill";
      spCd.textContent = `⏳ ${pkg.countdown_per_shot_sec}s/tấm`;
      const spFrames = document.createElement("span");
      spFrames.className = "pkg-spec-pill";
      spFrames.textContent = hasMatchingFrames ? `🖼️ ${matchCount} khung` : "🖼️ 0 khung";
      specs.append(spShots, spDur, spCd, spFrames);

      const desc = document.createElement("div");
      desc.className = "package-card-desc";
      desc.textContent = hasMatchingFrames
        ? (pkg.description || "")
        : `Hiện chưa có mẫu khung ${reqSlots} ô khả dụng. Vui lòng chọn gói khác.`;

      card.append(topRow, specs, desc);

      card.addEventListener("click", () => {
        if (!hasMatchingFrames) {
          showToast(`⚠️ Chưa có mẫu khung ${reqSlots} ô — vui lòng chọn gói khác!`);
          return;
        }
        if (state.captureEnded) {
          showToast("🔒 Phiên chụp đã kết thúc, không thể đổi gói chụp.");
          return;
        }
        applySelectedPackage(pkg, false);
        updatePackageCheckoutBar();
      });

      packageGrid.appendChild(card);
    });
  }

  if (btnConfirmPackageAndPay) {
    btnConfirmPackageAndPay.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      console.log("[Step4] Click 'Xác nhận gói & Chụp ngay'", {
        currentScreen: state.currentScreen,
        submittingPackage: state.submittingPackage,
        captureEnded: state.captureEnded,
        boothToken: state.boothToken,
        pricingEnabled: state.pricingEnabled,
        selectedPackageId: state.selectedPackageId,
        selectedPrintPackageId: state.selectedPrintPackageId,
      });
      if (state.submittingPackage) return;
      if (state.captureEnded) {
        showToast("🔒 Phiên chụp đã kết thúc.");
        return;
      }
      const pkg = getSelectedPackage();
      if (!pkg) {
        showToast("⚠️ Vui lòng chọn một gói chụp trước.");
        goToScreen(3);
        return;
      }
      handleSelectPackageStep(pkg);
    });
  }

  async function handleSelectPackageStep(pkg) {
    if (state.submittingPackage) return;
    userNavigatedPastWelcome = true;
    const custName = customerNameInput ? customerNameInput.value.trim() : "";
    const custClass = customerClassInput ? customerClassInput.value.trim() : "";
    console.log("[Step4] Validating customer info:", { custName, custClass, pkgId: pkg.id });
    if (customerNameInput && !custName) {
      showToast("⚠️ Vui lòng nhập Tên nhóm / Họ tên đại diện trước khi tiếp tục!");
      goToScreen(2);
      customerNameInput.focus();
      return;
    }
    if (customerClassInput && !custClass) {
      showToast("⚠️ Vui lòng nhập Lớp / CLB (VD: DH15SNV1) trước khi tiếp tục!");
      goToScreen(2);
      customerClassInput.focus();
      return;
    }

    const pp = getSelectedPrintPackage();
    const printPkgId = pp ? pp.id : null;
    const expectedTotal = getPackageEffectivePrice(pkg) + getPrintPackageEffectivePrice(pp);
    const isFreeNow = !state.pricingEnabled || expectedTotal <= 0;
    console.log("[Step4] Computed pricing:", {
      pricingEnabled: state.pricingEnabled,
      expectedTotal,
      isFreeNow,
      printPkgId,
    });

    state.submittingPackage = true;
    setButtonBusy(
      btnConfirmPackageAndPay,
      true,
      isFreeNow ? "Đang mở Camera..." : "Đang tạo mã thanh toán..."
    );

    try {
      // Auto-create booth session token if missing (NEVER jumps back to Step 1!)
      let tok = await ensureBoothSessionToken(false);
      if (!tok) {
        console.warn("[Step4] No session token returned (auth required or failed) — staying on Step 4");
        return;
      }

      const reqBody = JSON.stringify({
        package_id: pkg.id,
        print_package_id: printPkgId,
        customer_name: custName,
        customer_class: custClass,
      });

      console.log(`[Step4] POST /api/sessions/${tok}/select-package`, reqBody);
      let res = await fetchWithTimeout(
        `/api/sessions/${encodeURIComponent(tok)}/select-package`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: reqBody,
        },
        25000
      );
      console.log("[Step4] select-package HTTP status:", res.status);

      // If stored session token was stale/ended/belonged to another session (404/409/403), allocate a fresh token & retry ONCE
      if (res.status === 404 || res.status === 409 || res.status === 403) {
        console.warn(`[Step4] Stale/invalid session token (${res.status}), creating fresh session & retrying...`);
        state.boothToken = null;
        state.captureEnded = false;
        saveActiveBoothToken("");
        tok = await ensureBoothSessionToken(true);
        if (!tok) return;
        res = await fetchWithTimeout(
          `/api/sessions/${encodeURIComponent(tok)}/select-package`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: reqBody,
          },
          25000
        );
        console.log("[Step4] Retry select-package HTTP status:", res.status);
      }

      // If Render momentarily returned 502/503, retry once automatically before reporting error
      if (res.status >= 500 && res.status <= 504) {
        console.warn(`[Step4] Server transient HTTP ${res.status}, retrying select-package once...`);
        await new Promise((r) => setTimeout(r, 800));
        res = await fetchWithTimeout(
          `/api/sessions/${encodeURIComponent(tok)}/select-package`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: reqBody,
          },
          25000
        );
      }

      if (handleAuthFailure(res.status)) return;
      const data = await res.json().catch(() => ({}));
      console.log("[Step4] select-package response:", data);
      if (!res.ok) throw new Error(data.detail || `Lỗi máy chủ (HTTP ${res.status})`);

      if (data.session) {
        state.boothSession = data.session;
        state.cameraSessionId = data.session.photo_folder_id || state.cameraSessionId;
        if (data.session.photo_folder_id) {
          state.selectedSessionId = data.session.photo_folder_id;
        }
      }

      // Free Mode (0đ) or already paid -> jump IMMEDIATELY to Screen 6 (Camera), NEVER Screen 1!
      if (data.unlocked || data.free || data.already_paid) {
        console.log("[Step4] Unlocked/Free -> transitioning directly to Screen 6 (Camera)");
        state.unlockedPackageIds.add(pkg.id);
        applySelectedPackage(pkg, true);
        syncBoothStepperUI();
        goToScreen(6);
        return;
      }

      if (!data.order || !data.payment) {
        throw new Error("Không nhận được thông tin thanh toán VietQR từ máy chủ.");
      }

      console.log("[Step4] Paid order created -> transitioning to Screen 5 (VietQR):", data.order.order_code);
      syncBoothStepperUI();
      openScreen5Vietqr(pkg, data.order, data.payment, data.item_label || pkg.name);
    } catch (err) {
      // NEVER reset or redirect to Screen 1 on error — stay strictly on Screen 4 and show clear toast!
      const isTimeout = err && (err.name === "AbortError" || String(err.message || "").includes("Request timeout"));
      const msg = isTimeout
        ? "Kết nối máy chủ quá thời gian (25s) — vui lòng bấm thử lại!"
        : (err && err.message) || "Không thể xác nhận gói chụp, vui lòng thử lại!";
      console.error("[Step4] Error (staying on Screen 4):", err);
      showToast("❌ " + msg);
    } finally {
      state.submittingPackage = false;
      setButtonBusy(btnConfirmPackageAndPay, false);
      updatePackageCheckoutBar();
    }
  }

  function openScreen5Vietqr(pkg, ord, pay, itemLabel = "") {
    state.pendingOrder = { order_code: ord.order_code, package_id: pkg.id, booth_token: state.boothToken };
    screen5PollFailCount = 0;
    screen5PollInFlight = false;
    if (btnScreen5RetryPoll) btnScreen5RetryPoll.classList.add("hidden");

    if (screen5QrImg) screen5QrImg.src = safeUrl(pay.qr_image_url) || pay.qr_image_url;
    if (screen5ItemLabel) screen5ItemLabel.textContent = itemLabel || pkg.name;
    if (screen5Amount) screen5Amount.textContent = `${Number(ord.amount).toLocaleString("vi-VN")}đ`;
    if (screen5BankName) screen5BankName.textContent = pay.bank_id || "BIDV";
    if (screen5AccountNo) screen5AccountNo.textContent = pay.account_no || "-";
    if (screen5AccountName) screen5AccountName.textContent = pay.account_name || "-";
    if (screen5OrderCode) screen5OrderCode.textContent = ord.order_code;
    if (screen5StatusPill) {
      screen5StatusPill.textContent = "⏳ Đang chờ thanh toán (tự kiểm tra mỗi 3 giây)...";
      screen5StatusPill.classList.remove("ready");
    }

    if (btnScreen5Payos) {
      if (pay.checkout_url) {
        btnScreen5Payos.href = safeUrl(pay.checkout_url);
        btnScreen5Payos.classList.remove("hidden");
      } else {
        btnScreen5Payos.classList.add("hidden");
      }
    }

    goToScreen(5);
    scheduleScreen5Poll(pkg, 3000);
  }

  async function checkPendingSessionPayment(pkg) {
    if (!state.pendingOrder || screen5PollInFlight) return;
    screen5PollInFlight = true;
    try {
      let paidNow = false;
      if (state.pendingOrder.booth_token) {
        const pRes = await fetchWithTimeout(
          `/api/sessions/${encodeURIComponent(state.pendingOrder.booth_token)}/payment-status`,
          { cache: "no-store" },
          8000
        );
        if (!pRes.ok) throw new Error(`HTTP ${pRes.status}`);
        const pData = await pRes.json();
        screen5PollFailCount = 0;
        if (btnScreen5RetryPoll) btnScreen5RetryPoll.classList.add("hidden");
        if (state.boothSession && pData.status) {
          state.boothSession.status = pData.status;
        }
        if (pData.paid) {
          paidNow = true;
        } else if (pData.order_status === "expired") {
          if (screen5StatusPill) screen5StatusPill.textContent = "⚠️ Mã QR đã hết hạn — bấm Quay lại để tạo mã mới.";
          stopScreen5Polling();
          return;
        } else if (screen5StatusPill) {
          screen5StatusPill.textContent = "⏳ Đang chờ thanh toán (tự kiểm tra mỗi 3 giây)...";
        }
      }
      if (!paidNow && state.pendingOrder.order_code) {
        const stRes = await fetchWithTimeout(
          `/api/orders/${encodeURIComponent(state.pendingOrder.order_code)}/status`,
          { cache: "no-store" },
          8000
        );
        if (stRes.ok) {
          const stData = await stRes.json();
          if (stData.unlocked || (stData.order && stData.order.status === "paid")) {
            paidNow = true;
          } else if (stData.order && stData.order.status === "expired") {
            if (screen5StatusPill) screen5StatusPill.textContent = "⚠️ Mã QR đã hết hạn — bấm Quay lại để tạo mã mới.";
            stopScreen5Polling();
            return;
          }
        }
      }
      if (paidNow) {
        const paidPkgId = state.pendingOrder.package_id;
        state.unlockedPackageIds.add(paidPkgId);
        if (state.boothSession && state.boothSession.status === "package_selected") {
          state.boothSession.status = "paid";
        }
        if (screen5StatusPill) {
          screen5StatusPill.textContent = "✅ Đã nhận thanh toán! Đang mở khóa Camera...";
          screen5StatusPill.classList.add("ready");
        }
        stopScreen5Polling();
        state.pendingOrder = null;
        setTimeout(() => {
          const matched = state.packages.find((p) => p.id === paidPkgId) || pkg;
          applySelectedPackage(matched, true);
          syncBoothStepperUI();
          goToScreen(6);
          showToast(`🎉 Thanh toán thành công ${matched.name}! Bật Camera và chụp ngay.`);
        }, 650);
      }
    } catch (_) {
      screen5PollFailCount += 1;
      if (screen5PollFailCount >= MAX_POLL_RETRIES) {
        stopScreen5Polling();
        if (screen5StatusPill) {
          screen5StatusPill.textContent = "⚠️ Mất kết nối mạng — hãy bấm 'Kiểm tra lại ngay' hoặc báo nhân viên quầy.";
        }
        if (btnScreen5RetryPoll) btnScreen5RetryPoll.classList.remove("hidden");
      } else if (screen5StatusPill) {
        screen5StatusPill.textContent = `⚠️ Mạng chậm, đang tự thử lại (${screen5PollFailCount}/${MAX_POLL_RETRIES})...`;
      }
    } finally {
      screen5PollInFlight = false;
    }
  }

  async function openVietqrForPackage(pkg) {
    try {
      const res = await fetchWithTimeout("/api/orders/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          package_id: pkg.id,
          session_id: state.selectedSessionId || "online_session",
        }),
      }, 10000);
      if (handleAuthFailure(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tạo mã thanh toán gói chụp");

      if (data.unlocked || data.free || data.already_paid) {
        state.unlockedPackageIds.add(pkg.id);
        applySelectedPackage(pkg, true);
        return;
      }

      const ord = data.order;
      const pay = data.payment;
      state.pendingOrder = { order_code: ord.order_code, package_id: pkg.id };

      vietqrImg.src = safeUrl(pay.qr_image_url) || pay.qr_image_url;
      vietqrFrameName.textContent = data.frame_name || pkg.name;
      vietqrAmount.textContent = `${Number(ord.amount).toLocaleString("vi-VN")}đ`;
      vietqrBankInfo.textContent = `${pay.bank_id || ""} • ${pay.account_no || ""}`.trim();
      vietqrAccountName.textContent = pay.account_name || "-";
      vietqrOrderCode.textContent = ord.order_code;
      vietqrStatusPill.textContent = "⏳ Đang chờ thanh toán gói chụp...";
      vietqrStatusPill.classList.remove("ready");

      if (pay.checkout_url) {
        btnPayosCheckout.href = safeUrl(pay.checkout_url);
        btnPayosCheckout.classList.remove("hidden");
      } else {
        btnPayosCheckout.classList.add("hidden");
      }

      vietqrModal.classList.remove("hidden");
      stopVietqrPolling();
      const schedulePkgOrderPoll = () => {
        if (!state.pendingOrder) return;
        vietqrPollTimer = setTimeout(async () => {
          vietqrPollTimer = null;
          if (!state.pendingOrder) return;
          if (!document.hidden) {
            try {
              const stRes = await fetchWithTimeout(
                `/api/orders/${encodeURIComponent(state.pendingOrder.order_code)}/status`,
                { cache: "no-store" },
                10000
              );
              if (stRes.ok) {
                const stData = await stRes.json();
                if (stData.unlocked || (stData.order && stData.order.status === "paid")) {
                  const paidPkgId = state.pendingOrder.package_id;
                  state.unlockedPackageIds.add(paidPkgId);
                  vietqrStatusPill.textContent = "✅ Thanh toán thành công! Đang kích hoạt gói...";
                  vietqrStatusPill.classList.add("ready");
                  stopVietqrPolling();
                  setTimeout(() => {
                    closeVietqrModal();
                    const matched = state.packages.find((p) => p.id === paidPkgId) || pkg;
                    applySelectedPackage(matched, true);
                    showToast(`🎉 Đã mở khóa ${matched.name}! Bắt đầu chụp ngay.`);
                  }, 650);
                  return;
                } else if (stData.order && stData.order.status === "expired") {
                  vietqrStatusPill.textContent = "⚠️ Mã QR đã hết hạn — hãy đóng và tạo lại.";
                  stopVietqrPolling();
                  return;
                }
              }
            } catch (_) {}
          }
          if (state.pendingOrder) schedulePkgOrderPoll();
        }, 3000);
      };
      schedulePkgOrderPoll();
    } catch (err) {
      showToast("❌ " + err.message);
    }
  }

  function getEffectivePrice(fr) {
    if (!fr || !state.pricingEnabled) return 0;
    if (fr.effective_price !== undefined) return Math.max(0, Number(fr.effective_price || 0));
    return Math.max(0, Number(fr.price || 0));
  }

  function isFrameLocked(fr) {
    if (!state.pricingEnabled || !fr) return false;
    const effPrice = getEffectivePrice(fr);
    if (effPrice <= 0) return false;
    return !state.unlockedFrameIds.has(fr.id);
  }

  let vietqrPollTimer = null;

  function stopVietqrPolling() {
    if (vietqrPollTimer) {
      clearTimeout(vietqrPollTimer);
      vietqrPollTimer = null;
    }
  }

  function closeVietqrModal() {
    stopVietqrPolling();
    state.pendingOrder = null;
    vietqrModal.classList.add("hidden");
  }

  btnCloseVietqrModal.addEventListener("click", closeVietqrModal);
  vietqrModal.addEventListener("click", (e) => {
    if (e.target === vietqrModal) closeVietqrModal();
  });

  btnCopyOrderCode.addEventListener("click", async () => {
    const code = vietqrOrderCode.textContent.trim();
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      showToast(`📋 Đã copy nội dung chuyển khoản: ${code}`);
    } catch (_) {
      showToast(`Nội dung CK: ${code}`);
    }
  });

  async function openVietqrForFrame(fr) {
    try {
      const res = await fetchWithTimeout("/api/orders/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          frame_id: fr.id,
          session_id: state.selectedSessionId || "online_session",
        }),
      }, 10000);
      if (handleAuthFailure(res.status)) return;
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tạo mã thanh toán");

      if (data.unlocked || data.free || data.already_paid) {
        state.unlockedFrameIds.add(fr.id);
        if (data.order && data.order.order_code) {
          state.activeOrderCodeByFrame[fr.id] = data.order.order_code;
        }
        selectFrameNow(fr.id);
        showToast("✅ Khung này đã được mở khóa!");
        return;
      }

      const ord = data.order;
      const pay = data.payment;
      state.pendingOrder = { order_code: ord.order_code, frame_id: fr.id };

      vietqrImg.src = safeUrl(pay.qr_image_url) || pay.qr_image_url;
      vietqrFrameName.textContent = data.frame_name || fr.name;
      vietqrAmount.textContent = `+${Number(ord.amount).toLocaleString("vi-VN")}đ`;
      vietqrBankInfo.textContent = pay.bank_id || "BIDV";
      if (vietqrAccountNo) vietqrAccountNo.textContent = pay.account_no || "-";
      vietqrAccountName.textContent = pay.account_name || "-";
      vietqrOrderCode.textContent = ord.order_code;
      vietqrStatusPill.textContent = "⏳ Đang chờ thanh toán (tự kiểm tra mỗi 3 giây)...";
      vietqrStatusPill.classList.remove("ready");

      if (pay.checkout_url) {
        btnPayosCheckout.href = safeUrl(pay.checkout_url);
        btnPayosCheckout.classList.remove("hidden");
      } else {
        btnPayosCheckout.classList.add("hidden");
      }

      vietqrModal.classList.remove("hidden");
      stopVietqrPolling();
      const scheduleFrameOrderPoll = () => {
        if (!state.pendingOrder || !state.pendingOrder.frame_id) return;
        vietqrPollTimer = setTimeout(async () => {
          vietqrPollTimer = null;
          if (!state.pendingOrder || !state.pendingOrder.frame_id) return;
          if (!document.hidden) {
            await checkPendingFrameOrderStatus();
          }
          if (state.pendingOrder && state.pendingOrder.frame_id) {
            scheduleFrameOrderPoll();
          }
        }, 3000);
      };
      scheduleFrameOrderPoll();
    } catch (err) {
      showToast("❌ " + err.message);
    }
  }

  async function checkPendingFrameOrderStatus() {
    if (!state.pendingOrder || !state.pendingOrder.frame_id || framePollInFlight) return;
    framePollInFlight = true;
    try {
      const stRes = await fetchWithTimeout(
        `/api/orders/${encodeURIComponent(state.pendingOrder.order_code)}/status`,
        { cache: "no-store" },
        8000
      );
      if (!stRes.ok) throw new Error(`HTTP ${stRes.status}`);
      framePollFailCount = 0;
      const stData = await stRes.json();
      if (stData.unlocked || (stData.order && stData.order.status === "paid")) {
        const paidFrameId = state.pendingOrder.frame_id;
        const paidCode = state.pendingOrder.order_code;
        state.unlockedFrameIds.add(paidFrameId);
        state.activeOrderCodeByFrame[paidFrameId] = paidCode;
        vietqrStatusPill.textContent = "✅ Thanh toán thành công! Đang mở khóa khung...";
        vietqrStatusPill.classList.add("ready");
        stopVietqrPolling();
        setTimeout(() => {
          closeVietqrModal();
          selectFrameNow(paidFrameId);
          updateExportButton();
          showToast("🎉 Thanh toán thành công! Khung ảnh đã được mở khóa.");
        }, 650);
      } else if (stData.order && stData.order.status === "expired") {
        vietqrStatusPill.textContent = "⚠️ Mã QR đã hết hạn — hãy đóng và bấm chọn lại khung.";
        stopVietqrPolling();
      } else {
        vietqrStatusPill.textContent = "⏳ Đang chờ thanh toán (tự kiểm tra mỗi 3 giây)...";
      }
    } catch (_) {
      framePollFailCount += 1;
      if (framePollFailCount >= MAX_POLL_RETRIES) {
        stopVietqrPolling();
        vietqrStatusPill.textContent = "⚠️ Mất kết nối mạng — hãy đóng và bấm chọn lại khung hoặc báo nhân viên quầy.";
      } else {
        vietqrStatusPill.textContent = `⚠️ Mạng chậm, đang tự thử lại (${framePollFailCount}/${MAX_POLL_RETRIES})...`;
      }
    } finally {
      framePollInFlight = false;
    }
  }

  function findBestFrameForPhotoCount(shotCount) {
    if (!state.frames || !state.frames.length) return null;
    const count = Math.max(1, Number(shotCount) || 4);
    const unlocked = state.frames.filter((f) => !isFrameLocked(f));
    const pool = unlocked.length ? unlocked : state.frames;
    // 1. Exact slot count match (e.g. 5 captured shots -> 5-slot frame)
    const exact = pool.find((f) => Array.isArray(f.slots) && f.slots.length === count);
    if (exact) return exact;
    // 2. Nearest frame with slots <= shotCount (largest that fits without needing extra shots)
    const fitting = pool
      .filter((f) => Array.isArray(f.slots) && f.slots.length > 0 && f.slots.length <= count)
      .sort((a, b) => b.slots.length - a.slots.length);
    if (fitting.length) return fitting[0];
    // 3. Nearest frame overall
    const sorted = [...pool].sort(
      (a, b) => Math.abs(((a.slots || []).length || 4) - count) - Math.abs(((b.slots || []).length || 4) - count)
    );
    return sorted[0] || state.frames[0];
  }

  function renderSlotSelectorBar(containerEl, onSelectSlot) {
    if (!containerEl) return;
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    containerEl.replaceChildren();
    for (let i = 0; i < needed; i++) {
      const slot = state.selectedSlotPhotos[i];
      const isFilled = Boolean(slot && slot.photoId);
      const isActive = state.activeSlotIndex === i;
      const pIdx = isFilled ? resolvePhotoIndexInSession(slot.photoId) : -1;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className =
        "slot-chip-btn" +
        (isFilled ? " filled" : " empty") +
        (isActive ? " active" : "");
      btn.textContent = isFilled && pIdx >= 0 ? `Ô ${i + 1}: #${pIdx + 1}` : `Ô ${i + 1}${isFilled ? " ✓" : " (trống)"}`;
      btn.title = isActive
        ? `Đang chọn Ô #${i + 1} — bấm ảnh bất kỳ bên dưới để đặt vào Ô #${i + 1}`
        : `Bấm để chọn Ô #${i + 1} cần thay ảnh`;
      btn.addEventListener("click", () => {
        if (state.frameSelectLocked) return;
        setActiveSlotIndex(state.activeSlotIndex === i ? -1 : i);
        if (state.activeSlotIndex >= 0) {
          state.activeCropSlotIdx = state.activeSlotIndex;
          if (previewHint) {
            previewHint.textContent = `✏️ Đang chọn Ô #${i + 1} — bấm ảnh bất kỳ bên dưới (kể cả ảnh cuối) để đặt vào Ô #${i + 1}!`;
          }
        } else if (previewHint) {
          previewHint.textContent = "💡 Bấm vào 1 ô trên khung để thay ảnh hoặc căn chỉnh Zoom/Crop • Kéo Sticker trực tiếp";
        }
        updateSlotCropBarUI();
        renderPhotos();
        renderPreview();
        if (typeof onSelectSlot === "function") onSelectSlot();
      });
      containerEl.appendChild(btn);
    }
  }

  function renderPhotoPickerModal() {
    if (!photoPickerModal || !photoPickerModalGrid) return;
    const session = getSelectedSession();
    const frame = getSelectedFrame();
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    const total = session && Array.isArray(session.photos) ? session.photos.length : 0;
    const picked = getFilledSlotCount(needed);

    if (photoPickerTitle) {
      photoPickerTitle.textContent = `🖼️ Chọn đúng ${needed} ảnh cho khung "${(frame && frame.name) || `${needed} ô`}"`;
    }
    if (photoPickerSubtitle) {
      photoPickerSubtitle.textContent =
        state.activeSlotIndex >= 0
          ? `✏️ Đang chọn Ô #${state.activeSlotIndex + 1} — chạm vào bất kỳ ảnh nào (1..${total}) để đặt ngay vào Ô #${state.activeSlotIndex + 1}!`
          : `Bạn có ${total} ảnh cho khung ${needed} ô. Chạm chọn nút Ô (Ô 1..Ô ${needed}) bên dưới rồi chạm ảnh bất kỳ (kể cả ảnh ${total - 1}, ${total}) để xếp đúng ô! Toàn bộ ${total} ảnh lẻ gốc vẫn nằm trong mã QR.`;
    }
    if (photoPickerCountPill) {
      photoPickerCountPill.textContent = `Đã chọn ${picked} / ${needed} ô`;
      photoPickerCountPill.classList.toggle("ready", picked === needed);
    }
    if (btnConfirmPhotoPicker) {
      btnConfirmPhotoPicker.disabled = picked !== needed;
      btnConfirmPhotoPicker.textContent =
        picked === needed
          ? `✅ Xác nhận ${needed} ảnh vào khung`
          : `Chọn thêm ${Math.max(0, needed - picked)} ô nữa (${picked}/${needed})`;
    }

    renderSlotSelectorBar(modalSlotSelectorBar, renderPhotoPickerModal);

    photoPickerModalGrid.replaceChildren();
    if (!session || !session.photos || !session.photos.length) return;
    session.photos.forEach((p, idx) => {
      const assignedSlots = getSlotIndicesForPhoto(p.filename, needed);
      const isSelected = assignedSlots.length > 0;
      const tile = document.createElement("div");
      tile.className = "photo-tile" + (isSelected ? " selected" : "");
      const img = document.createElement("img");
      img.src = safeUrl(p.thumb_url);
      img.alt = `Ảnh #${idx + 1}`;
      img.loading = "lazy";
      tile.appendChild(img);

      const idxTag = document.createElement("div");
      idxTag.className = "photo-idx-tag";
      idxTag.textContent = `#${idx + 1}`;
      tile.appendChild(idxTag);

      if (isSelected) {
        const ord = document.createElement("div");
        ord.className = "photo-order";
        ord.textContent = assignedSlots.map((s) => `Ô${s + 1}`).join(",");
        tile.appendChild(ord);
      }
      tile.addEventListener("click", () => {
        togglePhotoSelection(p.filename);
        renderPhotoPickerModal();
      });
      photoPickerModalGrid.appendChild(tile);
    });
  }

  function openPhotoPickerModal() {
    if (!photoPickerModal) return;
    renderPhotoPickerModal();
    photoPickerModal.classList.remove("hidden");
  }

  function closePhotoPickerModal() {
    if (photoPickerModal) photoPickerModal.classList.add("hidden");
  }

  if (btnOpenPhotoPicker) {
    btnOpenPhotoPicker.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      openPhotoPickerModal();
    });
  }
  if (btnClosePhotoPicker) btnClosePhotoPicker.addEventListener("click", closePhotoPickerModal);
  if (btnConfirmPhotoPicker) btnConfirmPhotoPicker.addEventListener("click", closePhotoPickerModal);
  if (photoPickerModal) {
    photoPickerModal.addEventListener("click", (e) => {
      if (e.target === photoPickerModal) closePhotoPickerModal();
    });
  }
  if (btnModalAutoPick) {
    btnModalAutoPick.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      const session = getSelectedSession();
      if (!session || !session.photos.length) return;
      const needed = getRequiredSlotCount();
      resetAllSlots(needed);
      session.photos.slice(0, needed).forEach((p, idx) => {
        state.selectedSlotPhotos[idx] = {
          photoId: p.filename,
          photoIndex: idx,
          zoom: 1.0,
          offset_x: 0.0,
          offset_y: 0.0,
        };
      });
      syncMirrorsFromSlotPhotos();
      persistSessionPhotosToStorage();
      renderPhotos();
      renderPreview();
      renderPhotoPickerModal();
    });
  }
  if (btnModalClearPick) {
    btnModalClearPick.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      resetAllSlots(getRequiredSlotCount());
      setActiveSlotIndex(0);
      persistSessionPhotosToStorage();
      renderPhotos();
      renderPreview();
      renderPhotoPickerModal();
    });
  }

  function selectFrameNow(fid, opts = {}) {
    const prevFrame = getSelectedFrame();
    const prevSlots = prevFrame ? ((prevFrame.slots || []).length || Number(prevFrame.slot_count || 0)) : 0;
    state.selectedFrameId = fid;
    const needed = getRequiredSlotCount();
    const sameSlotCount = prevSlots > 0 && prevSlots === needed;

    if (sameSlotCount) {
      // Switching between frames with the SAME slot count (e.g. 8 ô -> 8 ô khác):
      // PRESERVE customer's exact per-slot photo assignments, order, and zoom/crop!
      ensureSelectedSlotArrayLength(needed);
      if (getFilledSlotCount(needed) < needed) {
        ensureSmartAutoFillSlots(needed);
      }
    } else {
      // Different slot count (or first frame selection): smartly preserve & auto-fill up to `needed` — NEVER wipe to 0/N!
      ensureSmartAutoFillSlots(needed);
      state.selectedSlotPhotos.forEach((s) => {
        if (s) {
          s.zoom = 1.0;
          s.offset_x = 0.0;
          s.offset_y = 0.0;
        }
      });
      syncMirrorsFromSlotPhotos();
    }

    setActiveSlotIndex(-1);
    state.activeCropSlotIdx = -1;
    updateSlotCropBarUI();
    renderFrames();
    renderPhotos();
    renderPreview();
  }

  formLogin.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAuthAlert();
    const ident = loginIdentifier.value.trim();
    const pw = loginPassword.value;
    if (!ident || !pw) {
      showAuthAlert("⚠️ Vui lòng nhập đầy đủ Email/MSSV và mật khẩu.");
      return;
    }

    btnLocalLoginSubmit.disabled = true;
    btnLocalLoginSubmit.textContent = "⏳ Đang đăng nhập...";
    try {
      const res = await fetch("/auth/login-local", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier: ident, password: pw }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Đăng nhập thất bại");
      loginPassword.value = "";
      await enterAuthenticatedApp(data.user);
      showToast(`👋 Chào mừng ${data.user.name}!`);
    } catch (err) {
      showAuthAlert("⚠️ " + err.message);
    } finally {
      btnLocalLoginSubmit.disabled = false;
      btnLocalLoginSubmit.textContent = "🚀 Đăng nhập";
    }
  });

  formRegister.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAuthAlert();
    const fullName = regFullName.value.trim();
    const ident = regIdentifier.value.trim();
    const pw = regPassword.value;
    const pw2 = regPasswordConfirm.value;

    if (fullName.length < 2) {
      showAuthAlert("⚠️ Vui lòng nhập họ và tên (tối thiểu 2 ký tự).");
      return;
    }
    if (ident.length < 3) {
      showAuthAlert("⚠️ Vui lòng nhập Mã số sinh viên hoặc Email hợp lệ.");
      return;
    }
    if (pw.length < 6) {
      showAuthAlert("⚠️ Mật khẩu phải có ít nhất 6 ký tự.");
      return;
    }
    if (pw !== pw2) {
      showAuthAlert("⚠️ Mật khẩu nhập lại không khớp.");
      return;
    }

    btnRegisterSubmit.disabled = true;
    btnRegisterSubmit.textContent = "⏳ Đang tạo tài khoản...";
    try {
      const res = await fetch("/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ full_name: fullName, identifier: ident, password: pw }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không thể tạo tài khoản");
      regPassword.value = "";
      regPasswordConfirm.value = "";
      await enterAuthenticatedApp(data.user);
      showToast(`🎉 Tạo tài khoản thành công! Chào ${data.user.name}!`);
    } catch (err) {
      showAuthAlert("⚠️ " + err.message);
    } finally {
      btnRegisterSubmit.disabled = false;
      btnRegisterSubmit.textContent = "✨ Tạo tài khoản & Vào chụp ngay";
    }
  });

  // ---------- Auth Boot ----------
  async function checkAuthAndBoot() {
    const params = new URLSearchParams(window.location.search);
    const authErr = params.get("auth_error");
    if (authErr) {
      loginAlert.classList.remove("hidden");
      if (authErr === "not_configured") {
        loginAlert.textContent =
          "⚠️ Đăng nhập Google chưa được cấu hình. Bạn vẫn có thể Tạo tài khoản mới / Đăng nhập bằng MSSV hoặc Email ở trên!";
      } else {
        loginAlert.textContent = "⚠️ Đăng nhập Google không thành công hoặc đã bị hủy. Vui lòng thử lại.";
      }
      window.history.replaceState({}, "", "/");
    }

    try {
      const infoRes = await fetch("/api/info");
      if (infoRes.ok) {
        const info = await infoRes.json();
        if (info.settings && info.settings.studio_name) {
          studioTitle.textContent = info.settings.studio_name;
          loginStudioTitle.textContent = info.settings.studio_name;
        }
      }
    } catch (_) {}

    try {
      const res = await fetch("/api/me");
      const data = await res.json();
      if (!data.authenticated || !data.user) {
        loginGate.classList.remove("hidden");
        appShell.classList.add("hidden");
        return;
      }

      await enterAuthenticatedApp(data.user);
    } catch (e) {
      console.error(e);
    }
  }

  btnLogout.addEventListener("click", async () => {
    stopCamera();
    saveActiveBoothToken("");
    try {
      await fetch("/auth/logout", { method: "POST" });
    } catch (_) {}
    window.location.href = "/";
  });

  // ---------- Mode Switcher (Camera / Upload) ----------
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const mode = tab.getAttribute("data-mode");
      document.querySelectorAll(".mode-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      if (mode === "camera") {
        paneCamera.classList.remove("hidden");
        paneUpload.classList.add("hidden");
      } else {
        paneCamera.classList.add("hidden");
        paneUpload.classList.remove("hidden");
      }
    });
  });

  // ---------- Live Camera Controls (iOS/Zalo playsinline hardened; zero rAF canvas overhead) ----------
  let intentionalCameraStop = false;
  let cameraRecovering = false;

  function enforceInlineCameraVideoAttrs(videoEl) {
    if (!videoEl) return;
    try {
      videoEl.playsInline = true;
      videoEl.muted = true;
      videoEl.autoplay = true;
      videoEl.controls = false;
      videoEl.removeAttribute("controls");
      videoEl.setAttribute("playsinline", "");
      videoEl.setAttribute("webkit-playsinline", "");
      videoEl.setAttribute("muted", "");
      videoEl.setAttribute("autoplay", "");
      videoEl.setAttribute("disablepictureinpicture", "");
    } catch (_) {}
  }

  enforceInlineCameraVideoAttrs(cameraVideo);

  function applyLiveVideoFilter() {
    const f = FILTERS[state.cameraFilter] || FILTERS.original;
    cameraVideo.style.filter = f.css && f.css !== "none" ? f.css : "none";
    if (camFilterBadge) camFilterBadge.textContent = f.label;
  }

  // ---------- MediaRecorder (Hardware-friendly MP4/VP8 first, 900kbps cap, 2s timeslice for smooth mobile FPS) ----------
  let activeMediaRecorder = null;
  let recordedVideoChunks = [];
  let recordedVideoMime = "";
  let recordedVideoBlob = null;
  let recorderStopTimer = null;

  function resetStaleMediaRecorder() {
    clearTimeout(recorderStopTimer);
    recorderStopTimer = null;
    const mr = activeMediaRecorder;
    activeMediaRecorder = null;
    if (mr) {
      try {
        mr.ondataavailable = null;
        mr.onstop = null;
        mr.onerror = null;
        if (mr.state && mr.state !== "inactive") {
          mr.stop();
        }
      } catch (_) {}
    }
    recordedVideoChunks = [];
    recordedVideoBlob = null;
    recordedVideoMime = "";
  }

  function pickSupportedVideoMimeType() {
    if (typeof window.MediaRecorder === "undefined" || typeof window.MediaRecorder.isTypeSupported !== "function") {
      return "";
    }
    // Prefer hardware-accelerated H.264/MP4 (avc3 handles dynamic mobile resolution changes cleanly!) & lightweight VP8 BEFORE heavy software VP9 on mobile!
    const candidates = [
      "video/mp4;codecs=avc3.42E01E",
      "video/mp4;codecs=avc1.42E01E",
      "video/mp4",
      "video/webm;codecs=vp8",
      "video/webm",
      "video/webm;codecs=vp9",
    ];
    for (const mime of candidates) {
      try {
        if (window.MediaRecorder.isTypeSupported(mime)) return mime;
      } catch (_) {}
    }
    return "";
  }

  function startSessionVideoRecording(stream) {
    if (!stream || typeof window.MediaRecorder === "undefined") return;
    if (activeMediaRecorder && activeMediaRecorder.state === "recording") return;
    recordedVideoChunks = [];
    recordedVideoBlob = null;
    recordedVideoMime = pickSupportedVideoMimeType();
    try {
      const opts = recordedVideoMime
        ? { mimeType: recordedVideoMime, videoBitsPerSecond: 900000 }
        : { videoBitsPerSecond: 900000 };
      const mr = new MediaRecorder(stream, opts);
      if (!recordedVideoMime && mr.mimeType) recordedVideoMime = mr.mimeType;
      mr.ondataavailable = (ev) => {
        if (ev && ev.data && ev.data.size > 0) {
          recordedVideoChunks.push(ev.data);
        }
      };
      mr.onerror = () => {
        recordedVideoChunks = [];
        recordedVideoBlob = null;
      };
      // 2000ms timeslice cuts GC & memory allocation jitter in half on mobile/Zalo WebView
      mr.start(2000);
      activeMediaRecorder = mr;
      clearTimeout(recorderStopTimer);
      // Cap live video at 45s to keep file lightweight (~2-4MB) for fast mobile streaming
      recorderStopTimer = setTimeout(() => {
        if (activeMediaRecorder && activeMediaRecorder.state === "recording") {
          stopAndCollectRecordedVideo().catch(() => {});
        }
      }, 45000);
    } catch (err) {
      console.warn("[Video] MediaRecorder unavailable:", err);
      activeMediaRecorder = null;
    }
  }

  function stopAndCollectRecordedVideo() {
    clearTimeout(recorderStopTimer);
    recorderStopTimer = null;
    if (recordedVideoBlob && recordedVideoBlob.size > 0) {
      return Promise.resolve({ blob: recordedVideoBlob, mime: recordedVideoMime || recordedVideoBlob.type || "video/mp4" });
    }
    const mr = activeMediaRecorder;
    if (!mr) {
      return Promise.resolve(null);
    }
    if (mr.state === "inactive") {
      activeMediaRecorder = null;
      const mime = recordedVideoMime || mr.mimeType || "video/mp4";
      const blob = recordedVideoChunks.length ? new Blob(recordedVideoChunks, { type: mime }) : null;
      recordedVideoChunks = [];
      if (blob && blob.size > 0) {
        recordedVideoBlob = blob;
        return Promise.resolve({ blob, mime });
      }
      return Promise.resolve(null);
    }
    return new Promise((resolve) => {
      let settled = false;
      const finalize = () => {
        if (settled) return;
        settled = true;
        activeMediaRecorder = null;
        const mime = recordedVideoMime || mr.mimeType || "video/mp4";
        const blob = recordedVideoChunks.length ? new Blob(recordedVideoChunks, { type: mime }) : null;
        recordedVideoChunks = [];
        if (blob && blob.size > 0) {
          recordedVideoBlob = blob;
          resolve({ blob, mime });
        } else {
          resolve(null);
        }
      };
      const safetyTimer = setTimeout(finalize, 3000);
      mr.onstop = () => {
        clearTimeout(safetyTimer);
        finalize();
      };
      try {
        mr.stop();
      } catch (_) {
        clearTimeout(safetyTimer);
        finalize();
      }
    });
  }

  function uploadRecordedVideoInBackground(token, collected) {
    if (!token || !collected || !collected.blob || collected.blob.size <= 0) return;
    const mime = (collected.mime || collected.blob.type || "video/mp4").split(";")[0].trim().toLowerCase();
    const ext = mime.includes("webm") ? "webm" : "mp4";
    const fd = new FormData();
    fd.append("file", collected.blob, `process_video.${ext}`);
    fetchWithTimeout(`/api/sessions/${encodeURIComponent(token)}/upload-video`, {
      method: "POST",
      body: fd,
    }, 30000).catch((err) => {
      console.warn("[Video] Background upload failed (server fallback active):", err);
    });
  }

  function showCameraRecoveryState(titleText, hintText) {
    if (!cameraPlaceholder) return;
    cameraPlaceholder.replaceChildren();
    const icon = document.createElement("div");
    icon.style.fontSize = "34px";
    icon.textContent = "📷";
    const title = document.createElement("strong");
    title.style.cssText = "font-size:15px; line-height:1.3;";
    title.textContent = titleText;
    const hint = document.createElement("span");
    hint.style.cssText = "font-size:12.5px; color:var(--text-muted); max-width:300px; line-height:1.4; text-align:center;";
    hint.textContent = hintText;
    const retryBtn = document.createElement("button");
    retryBtn.className = "btn btn-primary";
    retryBtn.id = "btnRetryCameraRecovery";
    retryBtn.type = "button";
    retryBtn.style.cssText = "min-height:44px; padding:0 20px; margin-top:2px;";
    retryBtn.textContent = "📷 Bật lại camera";
    retryBtn.addEventListener("click", () => startCamera());
    cameraPlaceholder.append(icon, title, hint, retryBtn);
    cameraPlaceholder.classList.remove("hidden");
  }

  async function ensureCameraStreamAlive(reason = "resume") {
    if (
      cameraRecovering ||
      intentionalCameraStop ||
      document.hidden ||
      state.currentScreen !== 6 ||
      state.captureEnded ||
      captureTimeExpired
    ) {
      return;
    }
    if (paneCamera && paneCamera.classList.contains("hidden")) return;
    if (!state.mediaStream) return;

    cameraRecovering = true;
    try {
      const tracks = state.mediaStream.getVideoTracks ? state.mediaStream.getVideoTracks() : [];
      const firstTrack = tracks[0] || null;
      const trackDead = !firstTrack || firstTrack.readyState === "ended" || firstTrack.enabled === false;
      if (trackDead) {
        console.warn(`[Camera] Stream track ended on ${reason}, restarting camera & resetting MediaRecorder...`);
        resetStaleMediaRecorder();
        await startCamera();
        return;
      }
      if (cameraVideo.paused || cameraVideo.readyState < 2) {
        enforceInlineCameraVideoAttrs(cameraVideo);
        try {
          await cameraVideo.play();
        } catch (playErr) {
          console.warn(`[Camera] video.play() failed on ${reason}, reacquiring stream:`, playErr);
          resetStaleMediaRecorder();
          await startCamera();
        }
      }
    } finally {
      cameraRecovering = false;
    }
  }

  if (cameraVideo) {
    cameraVideo.addEventListener("pause", () => {
      if (intentionalCameraStop || document.hidden || state.currentScreen !== 6 || state.captureEnded) return;
      // Defer slightly so iOS/Zalo transition settles before checking track readyState & resuming
      setTimeout(() => {
        ensureCameraStreamAlive("video_pause");
      }, 220);
    });
  }

  async function startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showCameraRecoveryState(
        "Không mở được Camera",
        "Hãy mở trang bằng Safari/Chrome (HTTPS) hoặc chọn tab Tải ảnh lên."
      );
      showToast("❌ Trình duyệt không hỗ trợ mở Camera.");
      return;
    }
    stopCamera();
    intentionalCameraStop = false;
    enforceInlineCameraVideoAttrs(cameraVideo);
    try {
      let stream = null;
      try {
        // Mobile-optimized 720p @ 24-30fps cap: smooth on iOS Safari & Zalo WebView without overheating
        stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: state.facingMode },
            width: { ideal: 1280 },
            height: { ideal: 720 },
            frameRate: { ideal: 24, max: 30 },
          },
          audio: false,
        });
      } catch (constraintErr) {
        const cn = String((constraintErr && constraintErr.name) || "");
        if (cn === "OverconstrainedError" || cn === "ConstraintNotSatisfiedError" || cn === "TypeError") {
          stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: { ideal: state.facingMode } },
            audio: false,
          });
        } else {
          throw constraintErr;
        }
      }
      // Always reset any stale MediaRecorder from a previous stream before attaching the new stream!
      resetStaleMediaRecorder();
      state.mediaStream = stream;
      enforceInlineCameraVideoAttrs(cameraVideo);
      cameraVideo.srcObject = stream;
      await cameraVideo.play().catch((playErr) => {
        console.warn("[Camera] Initial play() warning:", playErr);
      });
      cameraPlaceholder.classList.add("hidden");
      btnStopCamera.classList.remove("hidden");
      btnCapture.disabled = false;
      if (btnAutoShoot) btnAutoShoot.disabled = false;
      syncShotCountRowUI();
      updateRetakeButtonState();
      applyLiveVideoFilter();

      // Detect accidental camera unplug / iOS background track death -> reset MediaRecorder & offer clean recovery
      const vTracks = stream.getVideoTracks ? stream.getVideoTracks() : [];
      if (vTracks[0]) {
        vTracks[0].addEventListener("ended", () => {
          if (state.mediaStream === stream && !intentionalCameraStop && !state.captureEnded && state.currentScreen === 6) {
            resetStaleMediaRecorder();
            if (!document.hidden) {
              ensureCameraStreamAlive("track_ended");
            } else {
              stopCamera();
              showCameraRecoveryState(
                "Camera tạm ngắt kết nối",
                "Bấm Bật lại camera để tiếp tục chụp (ảnh đã chụp vẫn được giữ nguyên)."
              );
            }
          }
        });
      }

      if (!state.pkgTimerRunning && getSelectedPackage()) {
        startPackageSessionTimer();
      }
      startSessionVideoRecording(stream);
    } catch (err) {
      console.error(err);
      const errName = String((err && err.name) || "");
      let title = "Chưa bật được Camera";
      let hint = "Kiểm tra quyền Camera của trình duyệt rồi bấm Bật lại camera.";
      if (errName === "NotAllowedError" || errName === "PermissionDeniedError") {
        title = "Chưa cấp quyền Camera";
        hint = "Hãy cho phép quyền Camera trong trình duyệt / Zalo rồi bấm Bật lại camera.";
      } else if (errName === "NotFoundError" || errName === "DevicesNotFoundError") {
        title = "Không tìm thấy Camera";
        hint = "Kiểm tra thiết bị camera hoặc chuyển sang tab Tải ảnh lên.";
      } else if (errName === "NotReadableError" || errName === "TrackStartError") {
        title = "Camera đang bận";
        hint = "Đóng ứng dụng khác đang dùng camera rồi bấm Bật lại camera.";
      }
      showCameraRecoveryState(title, hint);
      showToast("❌ " + title);
    }
  }

  function stopCamera() {
    intentionalCameraStop = true;
    clearTimeout(recorderStopTimer);
    recorderStopTimer = null;
    if (activeMediaRecorder && activeMediaRecorder.state !== "inactive") {
      try {
        activeMediaRecorder.stop();
      } catch (_) {}
    }
    state.autoShooting = false;
    if (btnAutoShoot) {
      btnAutoShoot.textContent = `🎬 Chụp tự động (${getEffectiveTargetShotCount()} tấm)`;
      btnAutoShoot.disabled = true;
    }
    if (shotReviewOverlay) shotReviewOverlay.classList.add("hidden");
    if (state.mediaStream) {
      state.mediaStream.getTracks().forEach((t) => t.stop());
      state.mediaStream = null;
    }
    cameraVideo.srcObject = null;
    cameraPlaceholder.classList.remove("hidden");
    btnStopCamera.classList.add("hidden");
    btnCapture.disabled = true;
  }

  btnStartCamera.addEventListener("click", startCamera);
  btnStopCamera.addEventListener("click", stopCamera);

  btnToggleMirror.addEventListener("click", () => {
    state.mirror = !state.mirror;
    cameraVideo.classList.toggle("mirrored", state.mirror);
    btnToggleMirror.classList.toggle("active", state.mirror);
    btnToggleMirror.textContent = state.mirror ? "🪞 Lật gương Live: BẬT" : "🪞 Lật gương Live: TẮT";
  });

  btnSwitchCam.addEventListener("click", () => {
    state.facingMode = state.facingMode === "user" ? "environment" : "user";
    if (state.facingMode === "environment" && state.mirror) {
      state.mirror = false;
      cameraVideo.classList.remove("mirrored");
      btnToggleMirror.classList.remove("active");
      btnToggleMirror.textContent = "🪞 Lật gương Live: TẮT";
    } else if (state.facingMode === "user" && !state.mirror) {
      state.mirror = true;
      cameraVideo.classList.add("mirrored");
      btnToggleMirror.classList.add("active");
      btnToggleMirror.textContent = "🪞 Lật gương Live: BẬT";
    }
    if (state.mediaStream) startCamera();
  });

  if (timerRow) {
    timerRow.querySelectorAll(".chip-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.timerSeconds = Math.max(0, Number(btn.getAttribute("data-timer") || 0));
        ensureCaptureDurationHeadroom();
        updatePackageTimerUI();
        showToast(state.timerSeconds > 0 ? `⏱️ Đếm ngược mỗi tấm: ${state.timerSeconds} giây` : "⚡ Đã chọn chụp ngay lập tức");
      });
    });
  }

  if (shotCountRow) {
    shotCountRow.querySelectorAll(".chip-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = Math.max(6, Math.min(10, Number(btn.getAttribute("data-shots") || 6)));
        state.targetShotCount = chosen;
        ensureCaptureDurationHeadroom();
        updatePackageTimerUI();
        renderPhotos();
        showToast(`📸 Đã chọn chụp ${getEffectiveTargetShotCount()} tấm mỗi lượt (chụp dư để chọn ảnh đẹp ghép khung)!`);
      });
    });
  }

  liveFilterRow.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.cameraFilter = btn.getAttribute("data-cam-filter") || "original";
      liveFilterRow.querySelectorAll(".chip-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      applyLiveVideoFilter();
    });
  });

  async function runCountdown(sec) {
    cancelPerShotCountdown();
    if (captureTimeExpired || state.captureEnded || !state.mediaStream) return false;
    if (!sec || sec <= 0) return true;
    cameraCountdown.classList.remove("hidden");
    for (let i = sec; i >= 1; i--) {
      if (captureTimeExpired || state.captureEnded || !state.mediaStream || state.currentScreen !== 6) {
        cameraCountdown.classList.add("hidden");
        return false;
      }
      cameraCountdown.textContent = String(i);
      // Mall booth standard: crisp countdown beep on final 3 seconds
      if (i <= 3) {
        playCountdownBeep(i === 1);
      }
      const aborted = await new Promise((resolve) => {
        let settled = false;
        const finish = (wasAborted) => {
          if (settled) return;
          settled = true;
          clearTimeout(tid);
          if (perShotCountdownCancel === cancelThis) perShotCountdownCancel = null;
          resolve(wasAborted);
        };
        const cancelThis = () => finish(true);
        perShotCountdownCancel = cancelThis;
        const tid = setTimeout(() => finish(false), 950);
      });
      if (aborted || captureTimeExpired || state.captureEnded || !state.mediaStream || state.currentScreen !== 6) {
        cameraCountdown.classList.add("hidden");
        return false;
      }
    }
    cameraCountdown.classList.add("hidden");
    return true;
  }

  async function captureCameraFrame() {
    if (captureTimeExpired || state.captureEnded || !state.mediaStream || isCapturing || state.capturing || state.currentScreen !== 6) {
      return false;
    }
    const activePkg = getSelectedPackage();
    if (state.pricingEnabled && state.boothSession && !["paid", "capturing"].includes(state.boothSession.status)) {
      if (activePkg && isPackageLocked(activePkg)) {
        showToast("💳 Vui lòng chọn gói và hoàn tất thanh toán trước khi chụp!");
        handleSelectPackageStep(activePkg);
        return false;
      }
    }
    if (!state.pkgTimerRunning && activePkg) {
      startPackageSessionTimer();
    }
    if (captureTimeExpired || state.captureEnded) return false;

    isCapturing = true;
    state.capturing = true;
    btnCapture.disabled = true;

    try {
      const countdownOk = await runCountdown(state.timerSeconds);
      if (countdownOk === false || captureTimeExpired || state.captureEnded || !state.mediaStream || state.currentScreen !== 6) {
        return false;
      }

      // iOS Safari guard: wait briefly for first real decoded frame if videoWidth is still 0
      if (!cameraVideo.videoWidth || !cameraVideo.videoHeight) {
        await new Promise((resolve) => {
          let done = false;
          const finish = () => {
            if (done) return;
            done = true;
            cameraVideo.removeEventListener("loadeddata", finish);
            resolve();
          };
          cameraVideo.addEventListener("loadeddata", finish, { once: true });
          setTimeout(finish, 750);
        });
      }
      const vw = cameraVideo.videoWidth || 1280;
      const vh = cameraVideo.videoHeight || 720;
      // Cap camera capture to max 1280px & JPEG 0.84 (single fast encode, light RAM on mobile/Zalo)
      const MAX_CAM_SIDE = 1280;
      const camScale = Math.min(1, MAX_CAM_SIDE / Math.max(vw, vh));
      const cwOut = Math.max(2, Math.round(vw * camScale));
      const chOut = Math.max(2, Math.round(vh * camScale));
      captureCanvas.width = cwOut;
      captureCanvas.height = chOut;
      const cctx = captureCanvas.getContext("2d");

      // Mall booth mirror rule: Live <video> is mirrored for posing,
      // while captured / 300 DPI output is ALWAYS un-mirrored (true orientation, readable text).
      const filterDef = FILTERS[state.cameraFilter] || FILTERS.original;
      cctx.save();
      cctx.filter = filterDef.css && filterDef.css !== "none" ? filterDef.css : "none";
      cctx.drawImage(cameraVideo, 0, 0, cwOut, chOut);
      cctx.restore();

      // Subtle tint overlay matching Korean presets (applied ONLY once at capture moment, never in live loop!)
      if (filterDef.rosyOverlay > 0) {
        cctx.save();
        cctx.fillStyle = `rgba(255, 214, 228, ${filterDef.rosyOverlay})`;
        cctx.fillRect(0, 0, cwOut, chOut);
        cctx.restore();
      } else if (filterDef.warmOverlay > 0) {
        cctx.save();
        cctx.fillStyle = `rgba(255, 226, 178, ${filterDef.warmOverlay})`;
        cctx.fillRect(0, 0, cwOut, chOut);
        cctx.restore();
      } else if (filterDef.coolOverlay > 0) {
        cctx.save();
        cctx.fillStyle = `rgba(205, 232, 255, ${filterDef.coolOverlay})`;
        cctx.fillRect(0, 0, cwOut, chOut);
        cctx.restore();
      }

      if (captureTimeExpired || state.captureEnded || state.currentScreen !== 6) {
        return false;
      }

      playShutterSound();
      triggerFlashEffect();

      // Single JPEG encode (quality 0.84) + zero-base64-in-DOM ObjectURL preview!
      const blob = await new Promise((resolve) => captureCanvas.toBlob(resolve, "image/jpeg", 0.84));
      if (captureTimeExpired || state.captureEnded || state.currentScreen !== 6 || !blob) {
        return false;
      }
      const previewObjUrl = createTrackedObjectUrl(blob);
      const targetShotsNow = getEffectiveTargetShotCount();

      // Instant 1.3-second shot review overlay using lightweight ObjectURL while uploading in parallel
      const reviewPromise = (async () => {
        if (shotReviewOverlay && shotReviewImg && !captureTimeExpired && !state.captureEnded) {
          if (previewObjUrl) shotReviewImg.src = previewObjUrl;
          if (shotReviewBadge) {
            shotReviewBadge.textContent = `✨ Tấm #${state.pkgShotsTaken + 1} / ${targetShotsNow} • Xem lại nhanh`;
          }
          shotReviewOverlay.classList.remove("hidden");
        }
        await new Promise((r) => setTimeout(r, 1300));
        if (shotReviewOverlay) shotReviewOverlay.classList.add("hidden");
      })();

      // Lightweight backup for Render-restart recovery (stored off-DOM, never bound to <img> when ObjectURL/server URL exists)
      const backupDataUrl = createLightweightJpegDataUrl(captureCanvas, 1080, 0.78);
      const fd = new FormData();
      fd.append("file", blob, "capture.jpg");
      if (state.cameraSessionId) {
        fd.append("session_id", state.cameraSessionId);
      }
      if (state.boothToken) {
        fd.append("session_token", state.boothToken);
      }

      const [res] = await Promise.all([
        fetchWithTimeout("/api/camera-capture", { method: "POST", body: fd }, 20000),
        reviewPromise,
      ]);
      if (handleAuthFailure(res.status)) return false;
      if (captureTimeExpired || state.captureEnded || state.currentScreen !== 6) {
        revokeTrackedObjectUrl(previewObjUrl);
        return false;
      }
      const data = await res.json();
      if (res.status === 409) {
        revokeTrackedObjectUrl(previewObjUrl);
        state.captureEnded = true;
        stopCamera();
        syncBoothStepperUI();
        throw new Error(data.detail || "Phiên chụp đã kết thúc, không thể nhận thêm ảnh.");
      }
      if (!res.ok) {
        revokeTrackedObjectUrl(previewObjUrl);
        throw new Error(data.detail || "Không thể lưu ảnh chụp");
      }

      state.cameraSessionId = data.session_id;
      state.selectedSessionId = data.session_id;
      if (state.boothSession && state.boothSession.status !== "capture_ended" && state.boothSession.status !== "completed") {
        state.boothSession.status = "capturing";
        syncBoothStepperUI();
      }

      // Immediately store captured photo in authoritative in-memory list (ObjectURL for fast zero-base64 DOM thumb!)
      if (data.photo && data.photo.filename) {
        const existingIdx = state.capturedPhotos.findIndex((p) => p.filename === data.photo.filename);
        const entry = {
          filename: data.photo.filename,
          url: data.photo.url || previewObjUrl || "",
          thumb_url: previewObjUrl || data.photo.thumb_url || data.photo.url || "",
          object_url: previewObjUrl || "",
          data_url: backupDataUrl || "",
        };
        if (existingIdx === -1) state.capturedPhotos.push(entry);
        else {
          if (state.capturedPhotos[existingIdx].object_url && state.capturedPhotos[existingIdx].object_url !== previewObjUrl) {
            revokeTrackedObjectUrl(state.capturedPhotos[existingIdx].object_url);
          }
          state.capturedPhotos[existingIdx] = entry;
        }
      }

      await fetchSessions(false);
      // Auto-select newly captured photo into the first empty slot up to package required slots
      const reqPkgSlots = getRequiredPackageSlots();
      const needed = reqPkgSlots || getRequiredSlotCount();
      if (data.photo && data.photo.filename) {
        appendPhotoToFirstEmptySlot(data.photo.filename, needed);
      }
      persistSessionPhotosToStorage();
      state.pkgShotsTaken += 1;
      updatePackageTimerUI();
      renderPhotos();
      // Skip expensive Screen 7 composite canvas redraw while still on Screen 6!
      if (state.currentScreen === 7) {
        await renderPreview();
      }
      showToast(`📸 Đã chụp tấm #${state.pkgShotsTaken} / ${targetShotsNow}!`);
      return true;
    } catch (err) {
      if (shotReviewOverlay) shotReviewOverlay.classList.add("hidden");
      if (!captureTimeExpired && !state.captureEnded) {
        showToast("❌ Lỗi chụp ảnh: " + err.message);
      }
      return false;
    } finally {
      isCapturing = false;
      state.capturing = false;
      btnCapture.disabled = !state.mediaStream || state.captureEnded || captureTimeExpired;
      updateRetakeButtonState();
    }
  }

  btnCapture.addEventListener("click", captureCameraFrame);

  if (btnRetakeLastShot) {
    btnRetakeLastShot.addEventListener("click", async () => {
      if (isCapturing || state.capturing || state.captureEnded || captureTimeExpired) return;
      const session = getSelectedSession();
      const list = session && Array.isArray(session.photos) ? session.photos : [];
      if (!list.length) return;
      const lastPhoto = list[list.length - 1];
      if (!lastPhoto || !lastPhoto.filename) return;
      btnRetakeLastShot.disabled = true;
      try {
        const res = await fetch(
          `/api/user/photo/${encodeURIComponent(session.id)}/${encodeURIComponent(lastPhoto.filename)}`,
          { method: "DELETE" }
        );
        if (handleAuthFailure(res.status)) return;
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || "Không thể xóa ảnh vừa chụp");
        }
        const removed = (state.capturedPhotos || []).find((x) => x.filename === lastPhoto.filename);
        if (removed && removed.object_url) revokeTrackedObjectUrl(removed.object_url);
        state.capturedPhotos = (state.capturedPhotos || []).filter((x) => x.filename !== lastPhoto.filename);
        state.selectedSlotPhotos.forEach((slot) => {
          if (slot && slot.photoId === lastPhoto.filename) {
            slot.photoId = null;
            slot.photoIndex = -1;
          }
        });
        syncMirrorsFromSlotPhotos();
        persistSessionPhotosToStorage();
        state.pkgShotsTaken = Math.max(0, state.pkgShotsTaken - 1);
        await fetchSessions(false);
        updatePackageTimerUI();
        renderPhotos();
        showToast("🔄 Đã xóa tấm vừa chụp — tạo dáng và bấm Chụp lại nhé!");
      } catch (err) {
        showToast("❌ " + err.message);
      } finally {
        updateRetakeButtonState();
      }
    });
  }

  if (btnAutoShoot) {
    btnAutoShoot.addEventListener("click", async () => {
      if (!state.mediaStream || state.captureEnded) return;
      if (state.autoShooting) {
        state.autoShooting = false;
        btnAutoShoot.textContent = `🎬 Chụp tự động (${getEffectiveTargetShotCount()} tấm)`;
        showToast("⏸ Đã dừng chụp tự động.");
        return;
      }
      const targetShots = getEffectiveTargetShotCount();
      state.autoShooting = true;
      btnAutoShoot.textContent = "⏹ Dừng chụp tự động";
      try {
        while (
          state.autoShooting &&
          state.mediaStream &&
          !state.captureEnded &&
          !captureTimeExpired &&
          state.currentScreen === 6 &&
          state.pkgShotsTaken < targetShots
        ) {
          if (state.pkgTimeLeftSec <= 0 || captureTimeExpired) break;
          const ok = await captureCameraFrame();
          if (!ok || captureTimeExpired || state.captureEnded) break;
          // Comfortable 1.2s pose-prep breathing pause between consecutive auto-shots
          if (state.autoShooting && state.pkgShotsTaken < targetShots && !captureTimeExpired && !state.captureEnded) {
            showToast(`✨ Chuẩn bị tạo dáng tấm #${state.pkgShotsTaken + 1}/${targetShots}...`);
            await new Promise((r) => setTimeout(r, 1200));
          }
        }
        if (state.pkgShotsTaken >= targetShots && !state.captureEnded) {
          showToast(`🎉 Đã chụp xong ${targetShots} tấm! Hãy bấm "Chọn khung (Khóa Camera)" để chọn ảnh đẹp nhất nhé!`);
        }
      } finally {
        state.autoShooting = false;
        btnAutoShoot.textContent = `🎬 Chụp tự động (${getEffectiveTargetShotCount()} tấm)`;
        updateRetakeButtonState();
      }
    });
  }

  // ---------- Upload Multiple Photos ----------
  async function uploadSelectedFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    if (state.captureEnded) {
      showToast("🔒 Phiên chụp đã kết thúc, không thể tải thêm ảnh.");
      uploadPhotosInput.value = "";
      return;
    }
    showToast(`⏳ Đang tải lên ${files.length} ảnh...`);

    try {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      if (state.cameraSessionId) {
        fd.append("session_id", state.cameraSessionId);
      }
      if (state.boothToken) {
        fd.append("session_token", state.boothToken);
      }
      const res = await fetch("/api/upload-photos", { method: "POST", body: fd });
      if (handleAuthFailure(res.status)) return;
      const data = await res.json();
      if (res.status === 409) {
        state.captureEnded = true;
        stopCamera();
        syncBoothStepperUI();
        throw new Error(data.detail || "Phiên chụp đã kết thúc.");
      }
      if (!res.ok) throw new Error(data.detail || "Không thể tải ảnh lên");

      state.cameraSessionId = data.session_id;
      state.selectedSessionId = data.session_id;
      if (state.boothSession && !["capture_ended", "completed"].includes(state.boothSession.status)) {
        state.boothSession.status = "capturing";
        syncBoothStepperUI();
      }
      const uploadedPhotos = data.photos || [];
      for (let i = 0; i < uploadedPhotos.length; i++) {
        const p = uploadedPhotos[i];
        if (!p || !p.filename) continue;
        let dataUrlBackup = "";
        if (files[i]) {
          dataUrlBackup = await fileToLightweightJpegDataUrl(files[i], 1200, 0.78);
        }
        const existingIdx = state.capturedPhotos.findIndex((x) => x.filename === p.filename);
        const entry = {
          filename: p.filename,
          url: p.url || dataUrlBackup || "",
          thumb_url: p.thumb_url || p.url || dataUrlBackup || "",
          data_url: dataUrlBackup || "",
        };
        if (existingIdx === -1) state.capturedPhotos.push(entry);
        else state.capturedPhotos[existingIdx] = entry;
      }
      await fetchSessions(false);
      const reqPkgSlotsUp = getRequiredPackageSlots();
      const needed = reqPkgSlotsUp || getRequiredSlotCount();
      // Preserve existing camera shots & append uploaded files cleanly into empty slots up to package slot limit
      (data.files || []).forEach((fn) => {
        if (fn) appendPhotoToFirstEmptySlot(fn, needed);
      });
      persistSessionPhotosToStorage();
      setActiveSlotIndex(-1);
      renderSessionsBar();
      renderPhotos();
      await renderPreview();
      showToast(`✅ Đã tải lên ${data.photo_count} ảnh thành công!`);
    } catch (err) {
      showToast("❌ Lỗi tải ảnh: " + err.message);
    } finally {
      uploadPhotosInput.value = "";
    }
  }

  uploadDropzone.addEventListener("click", () => uploadPhotosInput.click());
  uploadPhotosInput.addEventListener("change", () => uploadSelectedFiles(uploadPhotosInput.files));
  uploadDropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    uploadDropzone.classList.add("dragover");
  });
  uploadDropzone.addEventListener("dragleave", () => uploadDropzone.classList.remove("dragover"));
  uploadDropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    uploadDropzone.classList.remove("dragover");
    uploadSelectedFiles(e.dataTransfer.files);
  });

  // ---------- Data Fetching ----------
  async function fetchFrames() {
    try {
      const res = await fetchWithTimeout("/api/frames", { cache: "no-store" }, 25000);
      if (!res.ok) return;
      const data = await res.json();
      state.frames = data.frames || [];
      if (data.pricing_enabled !== undefined) {
        state.pricingEnabled = Boolean(data.pricing_enabled);
      }
      if (data.free_watermark_enabled !== undefined) {
        state.freeWatermarkEnabled = Boolean(data.free_watermark_enabled);
      }
      const reqPkgSlotsFr = getRequiredPackageSlots();
      const curFrValid = state.frames.find((f) => f.id === state.selectedFrameId);
      const curFrMatchesPkg =
        curFrValid &&
        (!reqPkgSlotsFr || ((curFrValid.slots || []).length || Number(curFrValid.slot_count || 0)) === reqPkgSlotsFr);
      if (!curFrMatchesPkg && state.frames.length) {
        const matched = reqPkgSlotsFr
          ? state.frames.find((f) => ((f.slots || []).length || Number(f.slot_count || 0)) === reqPkgSlotsFr)
          : state.frames[0];
        state.selectedFrameId = matched ? matched.id : null;
      }
      if (state.currentScreen === 7 && state.selectedFrameId) {
        ensureSmartAutoFillSlots(getRequiredSlotCount());
      }
      renderFrames();
      renderPhotos();
      await renderPreview();
    } catch (e) {
      console.error(e);
    }
  }

  let sessionsFetchInFlight = false;

  async function fetchSessions(autoSelectNewest = false) {
    if (sessionsFetchInFlight) return;
    sessionsFetchInFlight = true;
    try {
      const prevNewest = state.sessions.length ? state.sessions[0].id : null;
      const res = await fetchWithTimeout("/api/user/sessions", { cache: "no-store" }, 15000);
      if (handleAuthFailure(res.status)) return;
      if (!res.ok) return;
      const data = await res.json();
      state.sessions = data.sessions || [];

      // STRICT SESSION ISOLATION: When a BoothSession token is active, NEVER fall back to
      // `state.sessions[0]` (a previous customer's folder!). Bind strictly to this token's `photo_folder_id`.
      const boundFolderId =
        (state.boothSession && state.boothSession.photo_folder_id) || state.cameraSessionId || "";
      if (state.boothToken && boundFolderId) {
        state.selectedSessionId = boundFolderId;
        state.cameraSessionId = boundFolderId;
      } else {
        const newestId = state.sessions.length ? state.sessions[0].id : null;
        const currentExists = state.sessions.some((s) => s.id === state.selectedSessionId);
        if (!currentExists) {
          state.selectedSessionId = newestId;
          resetAllSlots(0);
        } else if (autoSelectNewest && newestId && newestId !== prevNewest && !state.cameraSessionId) {
          state.selectedSessionId = newestId;
          resetAllSlots(0);
        }
      }

      const session = getSelectedSession();
      if (session && Array.isArray(session.photos) && session.photos.length > 0) {
        // Sync server photos into authoritative `state.capturedPhotos` while preserving local ObjectURL & backup data_url!
        const localDataUrls = new Map((state.capturedPhotos || []).map((p) => [p.filename, p.data_url || ""]));
        const localObjUrls = new Map((state.capturedPhotos || []).map((p) => [p.filename, p.object_url || ""]));
        state.capturedPhotos = session.photos.map((p) => ({
          filename: p.filename,
          url: p.url || "",
          thumb_url: localObjUrls.get(p.filename) || p.thumb_url || p.url || "",
          object_url: localObjUrls.get(p.filename) || "",
          data_url: localDataUrls.get(p.filename) || p.data_url || "",
        }));
        const validSet = new Set(session.photos.map((p) => p.filename));
        const neededNow = getRequiredSlotCount();
        ensureSelectedSlotArrayLength(neededNow);
        state.selectedSlotPhotos.forEach((slot) => {
          if (slot && slot.photoId) {
            if (!validSet.has(slot.photoId)) {
              slot.photoId = null;
              slot.photoIndex = -1;
            } else {
              slot.photoIndex = resolvePhotoIndexInSession(slot.photoId);
            }
          }
        });
        syncMirrorsFromSlotPhotos();
        if (state.currentScreen === 7 && getFilledSlotCount(neededNow) === 0 && state.selectedFrameId) {
          ensureSmartAutoFillSlots(neededNow);
        } else {
          persistSessionPhotosToStorage();
        }
      } else if (!state.capturedPhotos || state.capturedPhotos.length === 0) {
        // Only clear slots if we genuinely have 0 captured photos in BOTH server AND local memory!
        resetAllSlots(0);
      }

      renderSessionsBar();
      renderPhotos();
      // NEVER block mobile camera capture by downloading full-res frame/photos to draw hidden Screen 7 canvas!
      if (state.currentScreen === 7) {
        await renderPreview();
      }
    } catch (e) {
      if (!e || e.name !== "AbortError") console.warn("[Kiosk] fetchSessions:", e);
    } finally {
      sessionsFetchInFlight = false;
    }
  }

  async function fetchAlbum() {
    try {
      const res = await fetchWithTimeout("/api/album", { cache: "no-store" }, 25000);
      if (handleAuthFailure(res.status)) return;
      if (!res.ok) return;
      const data = await res.json();
      state.album = data.items || [];
      if (albumCountBadge) albumCountBadge.textContent = String(state.album.length);
      renderAlbumGrid();
    } catch (e) {
      if (!e || e.name !== "AbortError") console.warn("[Kiosk] fetchAlbum:", e);
    }
  }

  // ---------- Safe URL & Empty State Helpers (XSS-proof DOM API) ----------
  function safeUrl(u) {
    if (typeof u !== "string") return "";
    if (u.startsWith("/") || u.startsWith("https://") || u.startsWith("http://") || u.startsWith("blob:")) {
      return u;
    }
    return "";
  }

  function createEmptyState(titleText, bodyText, fullSpan = true) {
    const box = document.createElement("div");
    box.className = "empty-state";
    if (fullSpan) box.style.gridColumn = "1 / -1";
    const strong = document.createElement("strong");
    strong.textContent = titleText;
    box.appendChild(strong);
    if (bodyText) {
      box.appendChild(document.createTextNode(bodyText));
    }
    return box;
  }

  // ---------- Render Sessions Bar & Photo Tray ----------
  function renderSessionsBar() {
    sessionsMiniBar.replaceChildren();
    if (!state.sessions.length) return;

    state.sessions.slice(0, 10).forEach((s) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "session-pill-btn" + (s.id === state.selectedSessionId ? " active" : "");
      btn.textContent = `📂 ${s.name} (${s.photo_count})`;
      btn.addEventListener("click", () => {
        if (s.id !== state.selectedSessionId) {
          state.selectedSessionId = s.id;
          resetAllSlots(getRequiredSlotCount());
          renderSessionsBar();
          renderPhotos();
          renderPreview();
        }
      });
      sessionsMiniBar.appendChild(btn);
    });
  }

  let finishingCapture = false;

  function updateGoToFrameButtonState(totalInTray) {
    if (!btnGoToFrame) return;
    const hasPhotos = Number(totalInTray || 0) >= 1;
    btnGoToFrame.disabled = !hasPhotos || finishingCapture;
    btnGoToFrame.title = hasPhotos
      ? "Khóa Camera và chuyển sang bước chọn khung ảnh"
      : "Hãy chụp hoặc tải lên ít nhất 1 ảnh";
    if (goToFrameHint) {
      goToFrameHint.classList.toggle("hidden", hasPhotos);
    }
  }

  function renderPhotos() {
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    const pkgTarget = getEffectiveTargetShotCount();
    const session = getSelectedSession();
    const totalInTray = session && Array.isArray(session.photos) ? session.photos.length : 0;
    const count = getFilledSlotCount(needed);

    if (trayStatusPill) trayStatusPill.textContent = `Khay ảnh: ${totalInTray} / ${pkgTarget} ảnh`;
    if (pickPhotosHeading) {
      pickPhotosHeading.textContent = `Khay ảnh phiên chụp (${totalInTray}/${pkgTarget} tấm)`;
    }
    updateRetakeButtonState();
    if (selectedCountPill) {
      const activeTag = state.activeSlotIndex >= 0 ? ` • Đang sửa Ô ${state.activeSlotIndex + 1}` : "";
      selectedCountPill.textContent =
        `Khung ${needed} ô • Đã chọn ${count}/${needed}` +
        (totalInTray > needed ? ` (có ${totalInTray} ảnh)` : "") +
        activeTag;
      selectedCountPill.classList.toggle("ready", count === needed);
    }
    if (btnOpenPhotoPicker) {
      btnOpenPhotoPicker.classList.toggle("hidden", totalInTray <= needed);
    }
    if (s7ExtraPhotosNotice) {
      if (totalInTray > needed) {
        s7ExtraPhotosNotice.textContent =
          state.activeSlotIndex >= 0
            ? `✏️ Đang sửa Ô #${state.activeSlotIndex + 1}: bấm ảnh bất kỳ bên dưới (#1..#${totalInTray}) để đặt thẳng vào Ô #${state.activeSlotIndex + 1}!`
            : `💡 Bạn có ${totalInTray} ảnh cho khung ${needed} ô — bấm 1 ô trên khung (hoặc nút Ô 1..Ô ${needed}) rồi chọn ảnh bất kỳ (kể cả #${totalInTray - 1}, #${totalInTray}). Toàn bộ ${totalInTray} ảnh lẻ gốc đều có trong mã QR!`;
        s7ExtraPhotosNotice.classList.remove("hidden");
      } else {
        s7ExtraPhotosNotice.classList.add("hidden");
      }
    }

    renderSlotSelectorBar(s7SlotSelectorBar);
    updateGoToFrameButtonState(totalInTray);

    if (readyToFrameBanner && readyBannerTitle) {
      if (totalInTray >= pkgTarget) {
        readyBannerTitle.textContent = `🎉 Đã chụp đủ ${totalInTray} ảnh theo gói — bấm Chọn khung ngay!`;
        readyToFrameBanner.classList.remove("hidden");
      } else {
        readyToFrameBanner.classList.add("hidden");
      }
    }

    photoGrid.replaceChildren();
    if (screen7PhotoStrip) screen7PhotoStrip.replaceChildren();
    if (!session || !session.photos.length) {
      photoGrid.appendChild(
        createEmptyState(
          "Chưa có ảnh nào trong phiên chụp này",
          'Bật Camera để chụp trực tiếp hoặc chuyển sang tab "Tải ảnh lên".'
        )
      );
      updateExportButton();
      return;
    }

    session.photos.forEach((p, photoIdx) => {
      const assignedSlots = getSlotIndicesForPhoto(p.filename, needed);
      const isSelected = assignedSlots.length > 0;
      const badgeLabel = assignedSlots.map((s) => String(s + 1)).join(",");

      const tile = document.createElement("div");
      tile.className = "photo-tile" + (isSelected ? " selected" : "");

      const img = document.createElement("img");
      const memItem = (state.capturedPhotos || []).find((x) => x.filename === p.filename);
      const preferredThumb = (memItem && memItem.object_url) || p.thumb_url || p.url || "";
      img.src = safeUrl(preferredThumb);
      img.alt = `Ảnh #${photoIdx + 1}`;
      img.loading = "lazy";
      img.decoding = "async";
      tile.appendChild(img);

      const delBtn = document.createElement("button");
      delBtn.className = "photo-del-btn";
      delBtn.type = "button";
      delBtn.title = "Xóa để chụp lại";
      delBtn.textContent = "✕";
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        try {
          const res = await fetch(
            `/api/user/photo/${encodeURIComponent(session.id)}/${encodeURIComponent(p.filename)}`,
            { method: "DELETE" }
          );
          if (handleAuthFailure(res.status)) return;
          if (!res.ok) {
            const errBody = await res.json().catch(() => ({}));
            throw new Error(errBody.detail || "Không thể xóa ảnh");
          }
          const removedTile = (state.capturedPhotos || []).find((x) => x.filename === p.filename);
          if (removedTile && removedTile.object_url) revokeTrackedObjectUrl(removedTile.object_url);
          state.capturedPhotos = (state.capturedPhotos || []).filter((x) => x.filename !== p.filename);
          state.selectedSlotPhotos.forEach((slot) => {
            if (slot && slot.photoId === p.filename) {
              slot.photoId = null;
              slot.photoIndex = -1;
            }
          });
          syncMirrorsFromSlotPhotos();
          persistSessionPhotosToStorage();
          await fetchSessions(false);
          showToast("🗑️ Đã xóa ảnh — bạn có thể chụp lại!");
        } catch (err) {
          showToast("❌ " + err.message);
        }
      });
      tile.appendChild(delBtn);

      if (isSelected) {
        const ord = document.createElement("div");
        ord.className = "photo-order";
        ord.textContent = badgeLabel;
        tile.appendChild(ord);
      }

      tile.addEventListener("click", (e) => {
        if (e.target.closest(".photo-del-btn")) return;
        togglePhotoSelection(p.filename);
      });

      photoGrid.appendChild(tile);

      // Mirror compact selector tile into Screen 7 photo strip (ALWAYS shows all N captured photos 0..N-1)
      if (screen7PhotoStrip) {
        const s7Tile = document.createElement("div");
        s7Tile.className = "photo-tile" + (isSelected ? " selected" : "");
        s7Tile.title = `Ảnh #${photoIdx + 1}` + (isSelected ? ` (đang ở Ô ${badgeLabel})` : " (bấm để đặt vào ô đang chọn)");
        const s7Img = document.createElement("img");
        s7Img.src = safeUrl(preferredThumb);
        s7Img.alt = `Ảnh #${photoIdx + 1}`;
        s7Img.loading = "lazy";
        s7Img.decoding = "async";
        s7Tile.appendChild(s7Img);

        const idxTag = document.createElement("div");
        idxTag.className = "photo-idx-tag";
        idxTag.textContent = `#${photoIdx + 1}`;
        s7Tile.appendChild(idxTag);

        if (isSelected) {
          const ord2 = document.createElement("div");
          ord2.className = "photo-order";
          ord2.textContent = `Ô${badgeLabel}`;
          s7Tile.appendChild(ord2);
        }
        s7Tile.addEventListener("click", () => togglePhotoSelection(p.filename));
        screen7PhotoStrip.appendChild(s7Tile);
      }
    });

    updateExportButton();
  }

  function togglePhotoSelection(filename) {
    if (state.currentScreen === 7 && state.frameSelectLocked) return;
    if (!filename) return;
    const needed = getRequiredSlotCount();
    ensureSelectedSlotArrayLength(needed);
    const photoIdx = resolvePhotoIndexInSession(filename);
    const photoLabel = photoIdx >= 0 ? `Ảnh #${photoIdx + 1}` : "Ảnh";

    // Case 1: Customer explicitly selected a target slot (e.g. clicked Ô 8 on canvas or Ô 8 pill)
    // -> Assign ANY photo in 0..capturedPhotos.length-1 (including #9, #10!) DIRECTLY into that slot!
    if (state.activeSlotIndex >= 0 && state.activeSlotIndex < needed) {
      const targetSlot = state.activeSlotIndex;
      assignPhotoToSlot(targetSlot, filename, { resetCrop: true });
      state.activeCropSlotIdx = targetSlot;
      const nextEmpty = getFirstEmptySlotIndex(needed);
      setActiveSlotIndex(nextEmpty !== -1 ? nextEmpty : -1);
      updateSlotCropBarUI();
      if (previewHint) {
        previewHint.textContent =
          nextEmpty !== -1
            ? `✅ Đã đặt ${photoLabel} vào Ô #${targetSlot + 1}! Tiếp tục chọn ảnh cho Ô #${nextEmpty + 1}.`
            : `✅ Đã đặt ${photoLabel} vào Ô #${targetSlot + 1}! Bấm vào ô khác để đổi ảnh hoặc căn chỉnh Zoom/Crop.`;
      }
      showToast(`✅ Đã đặt ${photoLabel} vào Ô #${targetSlot + 1}!`);
      renderPhotos();
      renderPreview();
      return;
    }

    // Case 2: No specific activeSlotIndex highlighted -> fill first empty slot OR clear existing slot cleanly (no shift!)
    const existingSlots = getSlotIndicesForPhoto(filename, needed);
    const firstEmpty = getFirstEmptySlotIndex(needed);

    if (existingSlots.length === 0) {
      if (firstEmpty !== -1) {
        assignPhotoToSlot(firstEmpty, filename, { resetCrop: true });
        state.activeCropSlotIdx = firstEmpty;
        updateSlotCropBarUI();
        renderPhotos();
        renderPreview();
        return;
      }
      showToast(
        `💡 Tất cả ${needed} ô đã có ảnh — bấm chọn 1 ô trên khung (hoặc nút Ô 1..Ô ${needed}) rồi bấm ${photoLabel} để thay vào đúng ô đó!`
      );
      return;
    }

    // Photo is already in slot(s) -> remove it from its last slot WITHOUT shifting other slots,
    // and highlight that freed slot so the next clicked photo (e.g. #9 or #10) drops straight into it!
    const freedSlot = existingSlots[existingSlots.length - 1];
    clearSlot(freedSlot);
    setActiveSlotIndex(freedSlot);
    updateSlotCropBarUI();
    if (previewHint) {
      previewHint.textContent = `✏️ Ô #${freedSlot + 1} đang trống — bấm ảnh bất kỳ bên dưới để điền vào Ô #${freedSlot + 1}!`;
    }
    renderPhotos();
    renderPreview();
  }

  btnAutoPick.addEventListener("click", () => {
    if (state.frameSelectLocked) return;
    const session = getSelectedSession();
    if (!session || !session.photos.length) return;
    const needed = getRequiredSlotCount();
    resetAllSlots(needed);
    session.photos.slice(0, needed).forEach((p, idx) => {
      state.selectedSlotPhotos[idx] = {
        photoId: p.filename,
        photoIndex: idx,
        zoom: 1.0,
        offset_x: 0.0,
        offset_y: 0.0,
      };
    });
    syncMirrorsFromSlotPhotos();
    persistSessionPhotosToStorage();
    updateSlotCropBarUI();
    renderPhotos();
    renderPreview();
  });

  btnClearPick.addEventListener("click", () => {
    if (state.frameSelectLocked) return;
    resetAllSlots(getRequiredSlotCount());
    setActiveSlotIndex(0);
    persistSessionPhotosToStorage();
    updateSlotCropBarUI();
    renderPhotos();
    renderPreview();
  });

  async function proceedFromCameraToFrameStudio({ autoTriggered = false } = {}) {
    if (finishingCapture) return false;
    const curSession = getSelectedSession();
    const totalAvail = Math.max(
      (state.capturedPhotos || []).length,
      curSession && Array.isArray(curSession.photos) ? curSession.photos.length : 0
    );
    if (totalAvail <= 0) {
      if (!autoTriggered) {
        showToast("⚠️ Bạn chưa chụp hoặc tải tấm ảnh nào! Hãy chụp ảnh trước khi chọn khung.");
      }
      return false;
    }

    finishingCapture = true;
    setButtonBusy(
      btnGoToFrame,
      true,
      autoTriggered ? "Hết giờ — Đang chuyển sang Chọn khung..." : "Đang khóa Camera..."
    );
    try {
      // Screen 6 -> Screen 7: Cancel all timers/countdowns cleanly, collect recorded video, then lock Camera
      cancelActiveCaptureTasks({ lockOnly: true });
      clearAllCaptureDeadlines();
      if (captureZeroTimeoutOverlay) captureZeroTimeoutOverlay.classList.add("hidden");
      const collectedVideo = await stopAndCollectRecordedVideo();
      stopCamera();
      if (state.boothToken && collectedVideo && collectedVideo.blob && collectedVideo.blob.size > 0) {
        uploadRecordedVideoInBackground(state.boothToken, collectedVideo);
      }
      recordedVideoBlob = null;

      if (state.boothToken) {
        try {
          const res = await fetchWithTimeout(
            `/api/sessions/${encodeURIComponent(state.boothToken)}/finish-capture`,
            { method: "POST" },
            10000
          );
          if (res.ok) {
            const data = await res.json().catch(() => ({}));
            if (data.session) state.boothSession = data.session;
          }
        } catch (_) {
          // Proceed to frame selection even if network hiccupped; /complete enforces server state cleanly
        }
      }

      state.captureEnded = true;
      syncBoothStepperUI();

      // Ensure frames are loaded before picking matching frame
      if (!state.frames || !state.frames.length) {
        try {
          await fetchFrames();
        } catch (_) {}
      }

      // HARD PACKAGE <-> FRAME BINDING: Pick ONLY a frame matching `required_slots` (from chosen package)
      const latestSession = getSelectedSession();
      const capturedCount = Math.max(
        (state.capturedPhotos || []).length,
        latestSession && Array.isArray(latestSession.photos) ? latestSession.photos.length : 0
      );
      const reqPkgSlots = getRequiredPackageSlots();
      const targetSlots = reqPkgSlots || capturedCount;
      const exactMatchFrames = state.frames.filter(
        (f) => ((f.slots || []).length || Number(f.slot_count || 0)) === targetSlots
      );
      const unlockedExact = exactMatchFrames.find((f) => !isFrameLocked(f)) || exactMatchFrames[0] || null;
      if (unlockedExact && unlockedExact.id) {
        state.selectedFrameId = unlockedExact.id;
      } else {
        state.selectedFrameId = null;
      }
      const needed = state.selectedFrameId ? getRequiredSlotCount() : targetSlots;
      if (!state.selectedFrameId) {
        goToScreen(7);
        startFrameSelectTimer();
        showToast(`⚠️ Chưa có khung nào cho gói ${targetSlots} ảnh — bạn có thể bấm "Đổi gói chụp".`);
      } else {
        // Smart auto-fill: NEVER wipe capturedPhotos when entering Screen 7! Preserve valid selection & auto-fill up to `needed`.
        ensureSmartAutoFillSlots(needed);
        goToScreen(7);
        startFrameSelectTimer();
        if (autoTriggered) {
          showToast(
            `⏰ Hết giờ chụp! Đã chuyển sang Chọn Khung & Filter với toàn bộ ${capturedCount} ảnh đã chụp.`
          );
        } else if (capturedCount > needed) {
          showToast(
            `🔒 Đã tự xếp ${needed} ảnh vào khung — bạn có thể chọn ô trên khung để đổi ảnh trong ${capturedCount} tấm đã chụp!`
          );
        } else {
          showToast(`🔒 Đã khóa Camera! Đã tự điền ${getFilledSlotCount(needed)}/${needed} ảnh vào khung.`);
        }
      }
      return true;
    } catch (err) {
      showToast("❌ " + ((err && err.message) || "Không thể chuyển sang bước chọn khung."));
      return false;
    } finally {
      finishingCapture = false;
      setButtonBusy(btnGoToFrame, false);
      const curS = getSelectedSession();
      updateGoToFrameButtonState(curS && Array.isArray(curS.photos) ? curS.photos.length : 0);
    }
  }

  if (btnGoToFrame) {
    btnGoToFrame.addEventListener("click", async (e) => {
      e.preventDefault();
      await proceedFromCameraToFrameStudio({ autoTriggered: false });
    });
  }

  // ---------- Frame Category Filter & Render Frames ----------
  frameCategoryTabs.querySelectorAll(".frame-cat-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      state.selectedCategory = btn.getAttribute("data-cat") || "all";
      frameCategoryTabs.querySelectorAll(".frame-cat-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderFrames();
    });
  });

  function renderFrames() {
    const reqSlots = getRequiredPackageSlots();
    const isSlotMatch = (f) => {
      if (!reqSlots) return true;
      const sc = (f.slots || []).length || Number(f.slot_count || 0);
      return sc === reqSlots;
    };

    // STRICT HARD FILTER: ONLY show frames where frame.slot_count === required_slots (hide mismatched completely!)
    const allMatching = state.frames.filter(isSlotMatch);
    const counts = { all: allMatching.length, daily: 0, christmas: 0, tet: 0, mid_autumn: 0 };
    allMatching.forEach((f) => {
      const c = f.category || "daily";
      if (counts[c] !== undefined) counts[c] += 1;
    });

    // Auto-reset active category to "all" if the current tab has 0 matching frames
    if (state.selectedCategory !== "all" && (counts[state.selectedCategory] || 0) === 0) {
      state.selectedCategory = "all";
    }

    // Hide every category tab with count === 0; hide tab bar entirely if 0 matching frames
    if (frameCategoryTabs) {
      frameCategoryTabs.classList.toggle("hidden", allMatching.length === 0);
      frameCategoryTabs.querySelectorAll(".frame-cat-tab").forEach((btn) => {
        const cat = btn.getAttribute("data-cat") || "all";
        const cnt = counts[cat] || 0;
        const label = cat === "all" ? "Tất cả" : (CATEGORY_LABELS[cat] || cat);
        btn.textContent = `${label} (${cnt})`;
        const shouldHide = cat !== "all" ? cnt === 0 : allMatching.length === 0;
        btn.classList.toggle("hidden", shouldHide);
        btn.classList.toggle("active", cat === state.selectedCategory);
      });
    }

    // Auto-select the single matching frame automatically when exactly 1 frame matches this package
    if (allMatching.length === 1 && state.selectedFrameId !== allMatching[0].id && !isFrameLocked(allMatching[0])) {
      state.selectedFrameId = allMatching[0].id;
      const singleNeeded = getRequiredSlotCount();
      if (getFilledSlotCount(singleNeeded) < singleNeeded) {
        ensureSmartAutoFillSlots(singleNeeded);
      }
      if (allMatching[0].image_url) {
        loadImage(allMatching[0].image_url).catch(() => {});
      }
      updateExportButton();
      renderPreview().catch(() => {});
    }

    const orderedFrames =
      state.selectedCategory === "all"
        ? allMatching
        : allMatching.filter((f) => (f.category || "daily") === state.selectedCategory);

    frameCountPill.textContent = reqSlots
      ? `Gói ${reqSlots} ảnh • ${orderedFrames.length} khung khớp`
      : state.selectedCategory === "all"
      ? `${allMatching.length} mẫu khung`
      : `${orderedFrames.length} mẫu (${CATEGORY_LABELS[state.selectedCategory] || ""})`;

    frameGrid.replaceChildren();
    if (reqSlots > 0 && allMatching.length === 0) {
      const box = document.createElement("div");
      box.className = "frame-empty-switch-pkg";
      const msg = document.createElement("div");
      msg.style.fontWeight = "700";
      msg.style.marginBottom = "8px";
      msg.textContent = `⚠️ Chưa có khung nào cho gói ${reqSlots} ảnh.`;
      const swBtn = document.createElement("button");
      swBtn.type = "button";
      swBtn.className = "btn btn-primary btn-sm";
      swBtn.textContent = "🔄 Đổi gói chụp";
      swBtn.addEventListener("click", () => {
        state.captureEnded = false;
        state.selectedFrameId = null;
        goToScreen(3);
      });
      box.append(msg, swBtn);
      frameGrid.appendChild(box);
      return;
    }

    if (!orderedFrames.length) {
      frameGrid.appendChild(createEmptyState("Chưa có mẫu khung nào trong chủ đề này", ""));
      return;
    }

    orderedFrames.forEach((fr) => {
      const slotCnt = (fr.slots || []).length || Number(fr.slot_count || 0);
      const active = fr.id === state.selectedFrameId;
      const locked = isFrameLocked(fr);
      const effPrice = getEffectivePrice(fr);

      const card = document.createElement("div");
      card.className = "frame-card" + (active ? " active" : "");

      const wrap = document.createElement("div");
      wrap.className = "frame-thumb-wrap";
      const img = document.createElement("img");
      // Lightweight Cloudinary w_400 thumbnail for instant grid rendering; full-res PNG only loads when selected!
      img.src = buildCloudinaryThumbUrl(fr.image_url, 400);
      img.alt = fr.name || "";
      img.loading = "lazy";
      img.decoding = "async";
      wrap.appendChild(img);

      const title = document.createElement("div");
      title.className = "frame-card-title";
      title.title = fr.name || "";
      title.textContent = fr.name || "";

      const sub = document.createElement("div");
      sub.className = "frame-card-sub";
      const catName = CATEGORY_LABELS[fr.category || "daily"] || "Ngày thường";
      const isStrip = fr.format_type === "strip_2x6" || Number(fr.width || 1200) <= 700;
      const sizeTxt = isStrip ? "600×1800" : "1200×1800";
      sub.textContent = `${slotCnt} ô ảnh • ${sizeTxt} • ${catName}`;

      const pBadge = document.createElement("div");
      if (!state.pricingEnabled) {
        // Paid Mode OFF: ALL matching frames display calm green FREE / Miễn phí badge and unlock immediately
        pBadge.className = "frame-price-badge unlocked";
        pBadge.textContent = "FREE • Miễn phí";
      } else if (effPrice <= 0) {
        pBadge.className = "frame-price-badge unlocked";
        pBadge.textContent = state.freeWatermarkEnabled ? "FREE (Watermark)" : "FREE";
      } else if (!locked) {
        pBadge.className = "frame-price-badge unlocked";
        pBadge.textContent = `✅ Đã mở • +${effPrice.toLocaleString("vi-VN")}đ`;
      } else {
        pBadge.className = "frame-price-badge paid";
        pBadge.textContent = `🔒 +${effPrice.toLocaleString("vi-VN")}đ`;
      }

      card.append(wrap, title, sub, pBadge);
      if (reqSlots > 0 && slotCnt === reqSlots) {
        const matchTag = document.createElement("div");
        matchTag.className = "frame-match-badge";
        matchTag.textContent = `✨ Áp dụng cho gói ${reqSlots} ảnh`;
        card.appendChild(matchTag);
      }

      card.addEventListener("click", () => {
        if (state.frameSelectLocked) return;
        if (locked) {
          openVietqrForFrame(fr);
          return;
        }
        // Immediately preload full-res PNG with crossOrigin="anonymous" into cache for instant canvas composite
        if (fr.image_url) {
          loadImage(fr.image_url).catch(() => {});
        }
        if (fr.id !== state.selectedFrameId) {
          selectFrameNow(fr.id);
        }
      });
      frameGrid.appendChild(card);
    });
  }

  // ---------- Preview Filters, Footer Caption & Stickers ----------
  previewFilterRow.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      state.previewFilter = btn.getAttribute("data-filter") || "original";
      previewFilterRow.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderPreview();
    });
  });

  function syncFooterTextUI() {
    const hasText = Boolean((state.footerText || "").trim());
    if (btnClearFooterText) {
      btnClearFooterText.classList.toggle("hidden", !hasText);
    }
    if (!hasText) {
      state.footerSelected = false;
    }
  }

  footerCaptionInput.addEventListener("input", () => {
    if (state.frameSelectLocked) return;
    const prevHadText = Boolean((state.footerText || "").trim());
    state.footerText = footerCaptionInput.value;
    const nowHasText = Boolean((state.footerText || "").trim());
    if (!prevHadText && nowHasText) {
      // Spawn new text stamp in visible center (never hardcoded over bottom frame logo!)
      state.footerX = 0.5;
      state.footerY = 0.5;
      state.footerScale = 1.0;
      state.footerRotation = 0;
      state.footerSelected = true;
      state.selectedStickerId = null;
      setActiveSlotIndex(-1);
      updateStickerControlsUI();
    }
    syncFooterTextUI();
    renderPreview();
  });

  if (btnClearFooterText) {
    btnClearFooterText.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      state.footerText = "";
      state.footerSelected = false;
      if (footerCaptionInput) footerCaptionInput.value = "";
      syncFooterTextUI();
      renderPreview();
    });
  }

  if (footerBgModeRow) {
    footerBgModeRow.querySelectorAll(".chip-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.frameSelectLocked) return;
        state.footerBgMode = btn.getAttribute("data-fbg") || "transparent";
        footerBgModeRow.querySelectorAll(".chip-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderPreview();
      });
    });
  }

  footerColorRow.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      state.footerColor = btn.getAttribute("data-fcolor") || "auto";
      footerColorRow.querySelectorAll(".chip-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderPreview();
    });
  });

  function updateStickerControlsUI() {
    const sel = state.stickers.find((s) => s.id === state.selectedStickerId);
    if (!state.stickers.length) {
      stickerControls.classList.add("hidden");
      return;
    }
    stickerControls.classList.remove("hidden");
    if (sel) {
      stickerSizeRange.disabled = false;
      stickerSizeRange.value = String(Math.round(sel.size * 100));
      btnRemoveSelectedSticker.disabled = false;
    } else {
      stickerSizeRange.disabled = true;
      btnRemoveSelectedSticker.disabled = true;
    }
  }

  stickerPalette.querySelectorAll(".sticker-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      const type = btn.getAttribute("data-sticker");
      // Spawn near visible frame center with gentle spiral offset (never jammed into top-left photo corner!)
      const offsets = [
        [0.0, 0.0],
        [0.08, -0.06],
        [-0.08, 0.06],
        [0.08, 0.07],
        [-0.08, -0.07],
      ];
      const [ox, oy] = offsets[state.stickers.length % offsets.length];
      const newSt = {
        id: "st_" + Math.random().toString(36).slice(2, 9),
        type,
        x: Math.max(0.15, Math.min(0.85, 0.5 + ox)),
        y: Math.max(0.15, Math.min(0.85, 0.5 + oy)),
        size: 0.14,
        rotation: 0,
      };
      state.stickers.push(newSt);
      state.selectedStickerId = newSt.id;
      state.footerSelected = false;
      setActiveSlotIndex(-1);
      updateStickerControlsUI();
      renderPreview();
    });
  });

  stickerSizeRange.addEventListener("input", () => {
    if (state.frameSelectLocked) return;
    const sel = state.stickers.find((s) => s.id === state.selectedStickerId);
    if (!sel) return;
    sel.size = Number(stickerSizeRange.value) / 100;
    renderPreview();
  });

  btnRemoveSelectedSticker.addEventListener("click", () => {
    if (state.frameSelectLocked) return;
    if (!state.selectedStickerId) return;
    state.stickers = state.stickers.filter((s) => s.id !== state.selectedStickerId);
    state.selectedStickerId = state.stickers.length ? state.stickers[state.stickers.length - 1].id : null;
    updateStickerControlsUI();
    renderPreview();
  });

  btnClearAllStickers.addEventListener("click", () => {
    if (state.frameSelectLocked) return;
    state.stickers = [];
    state.selectedStickerId = null;
    updateStickerControlsUI();
    renderPreview();
  });

  // ---------- Vector Sticker Drawing on HTML5 Canvas (Matches Backend Pillow 1:1 with Rotation) ----------
  function getCanvasPxPerCssPx() {
    const rect = previewCanvas.getBoundingClientRect();
    if (!rect || rect.width <= 0) return 1.5;
    return previewCanvas.width / rect.width;
  }

  function getSelectionVisualBox(boxW, boxH) {
    const scaleRatio = getCanvasPxPerCssPx();
    // Guarantee >= 60x60 CSS px selection box so Top-Right Delete (X), Center drag, and Bottom-Right Resize/Rotate
    // NEVER overlap even on narrow 2x6 strips or small stickers on 390px iPhones!
    const minPx = Math.round(60 * scaleRatio);
    return {
      visW: Math.max(boxW, minPx),
      visH: Math.max(boxH, minPx),
      scaleRatio,
    };
  }

  function drawTransformSelectionOverlay(context, cx, cy, boxW, boxH, rotDeg) {
    const { visW, visH, scaleRatio } = getSelectionVisualBox(boxW, boxH);
    // Guaranteed >= 34x34 CSS px visual & touch handles on mobile (iPhone 390px) and desktop!
    const handleRad = Math.max(17, Math.round(17 * scaleRatio));
    const lw = Math.max(2, Math.round(2 * scaleRatio));
    const halfW = visW / 2;
    const halfH = visH / 2;

    context.save();
    context.translate(cx, cy);
    context.rotate((Number(rotDeg || 0) * Math.PI) / 180);

    // Clear selection border
    context.strokeStyle = "#ec4899";
    context.lineWidth = lw;
    context.setLineDash([Math.round(6 * scaleRatio), Math.round(4 * scaleRatio)]);
    context.strokeRect(-halfW, -halfH, visW, visH);
    context.setLineDash([]);

    // Top-Right Delete (X) Handle (>= 34x34 CSS px touch target)
    context.beginPath();
    context.arc(halfW, -halfH, handleRad, 0, Math.PI * 2);
    context.fillStyle = "#ef4444";
    context.fill();
    context.lineWidth = lw;
    context.strokeStyle = "#ffffff";
    context.stroke();

    const xArm = handleRad * 0.42;
    context.beginPath();
    context.moveTo(halfW - xArm, -halfH - xArm);
    context.lineTo(halfW + xArm, -halfH + xArm);
    context.moveTo(halfW + xArm, -halfH - xArm);
    context.lineTo(halfW - xArm, -halfH + xArm);
    context.strokeStyle = "#ffffff";
    context.lineWidth = Math.max(2.2, Math.round(2.4 * scaleRatio));
    context.lineCap = "round";
    context.stroke();

    // Bottom-Right Resize & Rotate Handle (>= 34x34 CSS px touch target)
    context.beginPath();
    context.arc(halfW, halfH, handleRad, 0, Math.PI * 2);
    context.fillStyle = "#1a1a1a";
    context.fill();
    context.lineWidth = lw;
    context.strokeStyle = "#ffffff";
    context.stroke();

    const rArm = handleRad * 0.44;
    context.beginPath();
    context.moveTo(halfW - rArm, halfH - rArm);
    context.lineTo(halfW + rArm, halfH + rArm);
    context.moveTo(halfW + rArm, halfH + rArm);
    context.lineTo(halfW + rArm * 0.25, halfH + rArm);
    context.moveTo(halfW + rArm, halfH + rArm);
    context.lineTo(halfW + rArm, halfH + rArm * 0.25);
    context.moveTo(halfW - rArm, halfH - rArm);
    context.lineTo(halfW - rArm * 0.25, halfH - rArm);
    context.moveTo(halfW - rArm, halfH - rArm);
    context.lineTo(halfW - rArm, halfH - rArm * 0.25);
    context.strokeStyle = "#ffffff";
    context.lineWidth = Math.max(2, Math.round(2.1 * scaleRatio));
    context.stroke();

    context.restore();
  }

  function drawVectorSticker(context, type, cx, cy, sizePx, isSelected, rotDeg = 0) {
    const r = sizePx * 0.40;
    context.save();
    context.translate(cx, cy);
    context.rotate((Number(rotDeg || 0) * Math.PI) / 180);
    context.lineJoin = "round";
    context.lineCap = "round";

    if (type === "heart") {
      context.beginPath();
      for (let i = 0; i <= 90; i++) {
        const t = (i / 90) * Math.PI * 2;
        const hx = 16 * Math.pow(Math.sin(t), 3);
        const hy = -(13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t));
        const px = hx * (r / 17.5);
        const py = hy * (r / 17.5);
        if (i === 0) context.moveTo(px, py);
        else context.lineTo(px, py);
      }
      context.closePath();
      context.fillStyle = "rgba(244, 63, 94, 0.97)";
      context.fill();
      context.lineWidth = Math.max(2, sizePx * 0.03);
      context.strokeStyle = "#ffffff";
      context.stroke();
    } else if (type === "star") {
      context.beginPath();
      for (let i = 0; i < 10; i++) {
        const ang = -Math.PI / 2 + i * (Math.PI / 5);
        const rad = i % 2 === 0 ? r * 1.05 : r * 0.46;
        const px = Math.cos(ang) * rad;
        const py = Math.sin(ang) * rad;
        if (i === 0) context.moveTo(px, py);
        else context.lineTo(px, py);
      }
      context.closePath();
      context.fillStyle = "rgba(250, 204, 21, 0.99)";
      context.fill();
      context.lineWidth = Math.max(2, sizePx * 0.03);
      context.strokeStyle = "#ffffff";
      context.stroke();
    } else if (type === "bow") {
      // Tails
      context.fillStyle = "rgba(236, 72, 153, 0.96)";
      context.beginPath();
      context.moveTo(-r * 0.12, r * 0.1);
      context.lineTo(-r * 0.55, r * 0.92);
      context.lineTo(-r * 0.22, r * 0.72);
      context.lineTo(-r * 0.02, r * 0.92);
      context.closePath();
      context.fill();

      context.beginPath();
      context.moveTo(r * 0.12, r * 0.1);
      context.lineTo(r * 0.55, r * 0.92);
      context.lineTo(r * 0.22, r * 0.72);
      context.lineTo(r * 0.02, r * 0.92);
      context.closePath();
      context.fill();

      // Loops
      context.fillStyle = "rgba(244, 114, 182, 0.99)";
      context.strokeStyle = "#ffffff";
      context.lineWidth = Math.max(2, sizePx * 0.03);
      [[-1], [1]].forEach(([dir]) => {
        context.beginPath();
        context.moveTo(0, 0);
        context.lineTo(dir * r * 0.96, -r * 0.62);
        context.lineTo(dir * r * 0.98, r * 0.42);
        context.closePath();
        context.fill();
        context.stroke();
      });

      // Knot
      context.beginPath();
      context.arc(0, 0, r * 0.24, 0, Math.PI * 2);
      context.fillStyle = "#db2777";
      context.fill();
      context.stroke();
    } else if (type === "sparkle") {
      const draw4 = (sx, sy, sr, col) => {
        context.beginPath();
        for (let i = 0; i < 8; i++) {
          const ang = -Math.PI / 2 + i * (Math.PI / 4);
          const rad = i % 2 === 0 ? sr : sr * 0.26;
          const px = sx + Math.cos(ang) * rad;
          const py = sy + Math.sin(ang) * rad;
          if (i === 0) context.moveTo(px, py);
          else context.lineTo(px, py);
        }
        context.closePath();
        context.fillStyle = col;
        context.fill();
        context.lineWidth = Math.max(1.5, sizePx * 0.025);
        context.strokeStyle = "#ffffff";
        context.stroke();
      };
      draw4(-r * 0.08, 0, r * 0.96, "#38bdf8");
      draw4(r * 0.62, -r * 0.56, r * 0.38, "#facc15");
      draw4(r * 0.52, r * 0.58, r * 0.28, "#f472b6");
    } else if (type === "flower") {
      const pr = r * 0.42;
      const dist = r * 0.48;
      context.lineWidth = Math.max(2, sizePx * 0.03);
      context.strokeStyle = "#ffffff";
      context.fillStyle = "#fbb6ce";
      for (let i = 0; i < 5; i++) {
        const ang = -Math.PI / 2 + i * ((Math.PI * 2) / 5);
        context.beginPath();
        context.arc(Math.cos(ang) * dist, Math.sin(ang) * dist, pr, 0, Math.PI * 2);
        context.fill();
        context.stroke();
      }
      context.beginPath();
      context.arc(0, 0, r * 0.3, 0, Math.PI * 2);
      context.fillStyle = "#facc15";
      context.fill();
    } else if (type === "crown") {
      context.beginPath();
      context.moveTo(-r * 0.85, r * 0.55);
      context.lineTo(-r * 0.95, -r * 0.42);
      context.lineTo(-r * 0.40, r * 0.02);
      context.lineTo(0, -r * 0.68);
      context.lineTo(r * 0.40, r * 0.02);
      context.lineTo(r * 0.95, -r * 0.42);
      context.lineTo(r * 0.85, r * 0.55);
      context.closePath();
      context.fillStyle = "#fbbf24";
      context.fill();
      context.lineWidth = Math.max(2, sizePx * 0.03);
      context.strokeStyle = "#ffffff";
      context.stroke();

      context.fillStyle = "#f59e0b";
      context.fillRect(-r * 0.86, r * 0.42, r * 1.72, r * 0.24);
      [
        [0, -r * 0.68, "#f43f5e"],
        [-r * 0.95, -r * 0.42, "#38bdf8"],
        [r * 0.95, -r * 0.42, "#38bdf8"],
      ].forEach(([gx, gy, col]) => {
        context.beginPath();
        context.arc(gx, gy, r * 0.14, 0, Math.PI * 2);
        context.fillStyle = col;
        context.fill();
      });
    }

    context.restore();
    if (isSelected) {
      drawTransformSelectionOverlay(context, cx, cy, sizePx, sizePx, rotDeg);
    }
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

  function getSlotCrop(idx) {
    const needed = Math.max(idx + 1, getRequiredSlotCount());
    ensureSelectedSlotArrayLength(needed);
    return state.selectedSlotPhotos[idx];
  }

  function updateSlotCropBarUI() {
    const idx = state.activeCropSlotIdx;
    const slot = idx >= 0 && state.selectedSlotPhotos[idx];
    if (idx < 0 || !slot || !slot.photoId) {
      slotCropBar.classList.add("hidden");
      return;
    }
    const c = getSlotCrop(idx);
    slotCropTitle.textContent = `✂️ Căn chỉnh ảnh Ô #${idx + 1}`;
    slotZoomRange.value = String(Math.round(c.zoom * 100));
    slotZoomVal.textContent = `${c.zoom.toFixed(1)}×`;
    btnTogglePanMode.classList.toggle("btn-primary", state.panMode);
    btnTogglePanMode.textContent = state.panMode ? "✋ Kéo ảnh: BẬT" : "✋ Kéo ảnh: TẮT";
    slotCropBar.classList.remove("hidden");
  }

  slotZoomRange.addEventListener("input", () => {
    if (state.frameSelectLocked) return;
    if (state.activeCropSlotIdx < 0) return;
    const c = getSlotCrop(state.activeCropSlotIdx);
    c.zoom = Number(slotZoomRange.value) / 100;
    slotZoomVal.textContent = `${c.zoom.toFixed(1)}×`;
    persistSessionPhotosToStorage();
    renderPreview();
  });

  btnTogglePanMode.addEventListener("click", () => {
    if (state.frameSelectLocked) return;
    state.panMode = !state.panMode;
    updateSlotCropBarUI();
    showToast(state.panMode ? "✋ Bật chế độ kéo căn ảnh trực tiếp trong ô!" : "Đã tắt kéo ảnh (bấm 2 ô để đổi vị trí).");
  });

  btnResetSlotCrop.addEventListener("click", () => {
    if (state.frameSelectLocked) return;
    if (state.activeCropSlotIdx < 0) return;
    const c = getSlotCrop(state.activeCropSlotIdx);
    c.zoom = 1.0;
    c.offset_x = 0.0;
    c.offset_y = 0.0;
    persistSessionPhotosToStorage();
    updateSlotCropBarUI();
    renderPreview();
  });

  slotCropBar.querySelectorAll("button[data-nudge]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.frameSelectLocked) return;
      if (state.activeCropSlotIdx < 0) return;
      const c = getSlotCrop(state.activeCropSlotIdx);
      const dir = btn.getAttribute("data-nudge");
      const step = 0.16;
      if (dir === "left") c.offset_x = Math.max(-1, c.offset_x - step);
      if (dir === "right") c.offset_x = Math.min(1, c.offset_x + step);
      if (dir === "up") c.offset_y = Math.max(-1, c.offset_y - step);
      if (dir === "down") c.offset_y = Math.min(1, c.offset_y + step);
      persistSessionPhotosToStorage();
      renderPreview();
    });
  });

  function drawImageCenterCrop(context, img, dx, dy, dw, dh, cropCfg = null) {
    const z = Math.max(1.0, Math.min(3.0, Number((cropCfg && cropCfg.zoom) || 1.0)));
    const ox = Math.max(-1.0, Math.min(1.0, Number((cropCfg && cropCfg.offset_x) || 0.0)));
    const oy = Math.max(-1.0, Math.min(1.0, Number((cropCfg && cropCfg.offset_y) || 0.0)));

    const iw = img.naturalWidth;
    const ih = img.naturalHeight;
    const imgRatio = iw / ih;
    const slotRatio = dw / dh;

    let baseSw = iw, baseSh = ih;
    if (imgRatio > slotRatio) {
      baseSw = ih * slotRatio;
    } else {
      baseSh = iw / slotRatio;
    }

    const sw = Math.max(2, baseSw / z);
    const sh = Math.max(2, baseSh / z);
    const maxPanX = Math.max(0, (iw - sw) / 2);
    const maxPanY = Math.max(0, (ih - sh) / 2);
    const cx = iw / 2 - ox * maxPanX;
    const cy = ih / 2 - oy * maxPanY;
    const sx = Math.max(0, Math.min(iw - sw, cx - sw / 2));
    const sy = Math.max(0, Math.min(ih - sh, cy - sh / 2));

    context.drawImage(img, sx, sy, sw, sh, dx, dy, dw, dh);
  }

  function hexLuminance(hex) {
    const c = (hex || "#ffffff").replace("#", "");
    if (c.length !== 6) return 255;
    const r = parseInt(c.slice(0, 2), 16);
    const g = parseInt(c.slice(2, 4), 16);
    const b = parseInt(c.slice(4, 6), 16);
    return 0.299 * r + 0.587 * g + 0.114 * b;
  }

  let renderSeq = 0;
  async function renderPreview() {
    const seq = ++renderSeq;
    const frame = getSelectedFrame();
    const session = getSelectedSession();

    // Preserve exact print aspect ratio: 1:3 for 2x6 strips (600x1800), 2:3 for 4x6 sheets (1200x1800)
    const isStrip = Boolean(frame && (frame.format_type === "strip_2x6" || Number(frame.width || 1200) <= 700));
    const targetCw = isStrip ? 360 : 600;
    const targetCh = isStrip ? 1080 : 900;
    if (previewCanvas.width !== targetCw || previewCanvas.height !== targetCh) {
      previewCanvas.width = targetCw;
      previewCanvas.height = targetCh;
    }
    previewCanvas.style.aspectRatio = isStrip ? "1 / 3" : "2 / 3";
    previewCanvas.style.maxWidth = "100%";
    previewCanvas.style.touchAction = "none";

    const cw = previewCanvas.width;
    const ch = previewCanvas.height;

    ctx.clearRect(0, 0, cw, ch);
    if (!frame) {
      ctx.fillStyle = "#F4F2EC";
      ctx.fillRect(0, 0, cw, ch);
      return;
    }

    const photoMap = new Map();
    if (session) {
      for (const p of session.photos) photoMap.set(p.filename, p.url || p.data_url || "");
    }

    ensureSelectedSlotArrayLength(frame.slots.length);
    const photoPromises = frame.slots.map((_, idx) => {
      const slotEntry = state.selectedSlotPhotos[idx];
      const fn = slotEntry && slotEntry.photoId;
      if (!fn || !photoMap.has(fn)) return Promise.resolve(null);
      return loadImage(photoMap.get(fn)).catch(() => null);
    });
    const framePromise = loadImage(frame.image_url).catch(() => null);

    const [loadedPhotos, frameImg] = await Promise.all([
      Promise.all(photoPromises),
      framePromise,
    ]);
    if (seq !== renderSeq) return;

    ctx.fillStyle = frame.bg_color || "#ffffff";
    ctx.fillRect(0, 0, cw, ch);

    const filterDef = FILTERS[state.previewFilter] || FILTERS.original;

    frame.slots.forEach((slot, idx) => {
      const sx = Math.round(slot.x * cw);
      const sy = Math.round(slot.y * ch);
      const sw = Math.max(1, Math.round(slot.w * cw));
      const sh = Math.max(1, Math.round(slot.h * ch));
      const radius = Math.round((slot.border_radius || 0) * (ch / 1800));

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
        ctx.filter = filterDef.css;
        drawImageCenterCrop(ctx, img, sx, sy, sw, sh, state.selectedSlotPhotos[idx] || null);
        ctx.filter = "none";
        if (filterDef.rosyOverlay > 0) {
          ctx.fillStyle = `rgba(255, 214, 228, ${filterDef.rosyOverlay})`;
          ctx.fillRect(sx, sy, sw, sh);
        } else if (filterDef.warmOverlay > 0) {
          ctx.fillStyle = `rgba(255, 226, 178, ${filterDef.warmOverlay})`;
          ctx.fillRect(sx, sy, sw, sh);
        } else if (filterDef.coolOverlay > 0) {
          ctx.fillStyle = `rgba(205, 232, 255, ${filterDef.coolOverlay})`;
          ctx.fillRect(sx, sy, sw, sh);
        }
      } else {
        ctx.fillStyle = "#F4F2EC";
        ctx.fillRect(sx, sy, sw, sh);
        ctx.fillStyle = "#7A7670";
        ctx.font = "600 24px 'Be Vietnam Pro', 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(`Ô ${idx + 1}`, sx + sw / 2, sy + sh / 2);
      }
      ctx.restore();
    });

    if (frameImg) {
      ctx.drawImage(frameImg, 0, 0, cw, ch);
    }

    // Measure & Draw Draggable/Rotatable Text Stamp (Matches Backend Pillow 1:1 via normalized 0..1 coords)
    lastFooterBox = null;
    const caption = (state.footerText || "").trim();
    if (caption) {
      ctx.save();
      const baseFont = cw <= 350 ? Math.max(12, Math.round(cw * 0.044)) : Math.max(14, Math.round(cw * 0.032));
      const fontSize = Math.max(10, Math.round(baseFont * Number(state.footerScale || 1.0)));
      ctx.font = `700 ${fontSize}px 'Be Vietnam Pro', 'Segoe UI', sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const cx = Math.round(Number(state.footerX ?? 0.5) * cw);
      const cy = Math.round(Number(state.footerY ?? 0.5) * ch);
      const rotDeg = Number(state.footerRotation || 0);
      const textW = Math.max(24, ctx.measureText(caption).width);
      const padX = Math.max(10, Math.round(fontSize * 0.72));
      const padY = Math.max(6, Math.round(fontSize * 0.36));
      const boxW = textW + padX * 2;
      const boxH = fontSize + padY * 2;
      lastFooterBox = { cx, cy, boxW, boxH, rotDeg };

      let fill = "#141414";
      let pillBg = "rgba(255, 255, 255, 0.80)";
      let shadowCol = "rgba(255, 255, 255, 0.72)";
      if (state.footerColor === "light" || (state.footerColor === "auto" && hexLuminance(frame.bg_color) < 135)) {
        fill = "#ffffff";
        pillBg = "rgba(15, 23, 42, 0.65)";
        shadowCol = "rgba(15, 23, 42, 0.72)";
      } else if (state.footerColor === "pink") {
        fill = "#db2777";
        pillBg = "rgba(255, 241, 247, 0.86)";
        shadowCol = "rgba(255, 255, 255, 0.80)";
      }

      ctx.translate(cx, cy);
      ctx.rotate((rotDeg * Math.PI) / 180);
      if (state.footerBgMode === "pill") {
        drawRoundedRectPath(ctx, -boxW / 2, -boxH / 2, boxW, boxH, Math.round(boxH * 0.48));
        ctx.fillStyle = pillBg;
        ctx.fill();
      } else {
        // Transparent (text only): crisp subtle readability shadow, zero pill covering frame logo
        ctx.shadowColor = shadowCol;
        ctx.shadowBlur = Math.max(2, Math.round(fontSize * 0.14));
        ctx.shadowOffsetX = Math.max(1, Math.round(fontSize * 0.05));
        ctx.shadowOffsetY = Math.max(1, Math.round(fontSize * 0.05));
      }
      ctx.fillStyle = fill;
      ctx.fillText(caption, 0, 0);
      ctx.restore();

      if (state.footerSelected) {
        drawTransformSelectionOverlay(ctx, cx, cy, boxW, boxH, rotDeg);
      }
    }

    // Draw Placed Stickers (normalized x, y, size + clockwise rotation degrees)
    state.stickers.forEach((st) => {
      drawVectorSticker(
        ctx,
        st.type,
        st.x * cw,
        st.y * ch,
        st.size * cw,
        st.id === state.selectedStickerId,
        Number(st.rotation || 0)
      );
    });

    // Watermark Preview ONLY when freeWatermarkEnabled is ON and frame is effectively free (0đ)
    if (state.freeWatermarkEnabled && getEffectivePrice(frame) <= 0) {
      ctx.save();
      ctx.font = "800 18px 'Segoe UI', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "rgba(255, 255, 255, 0.42)";
      ctx.fillText("PHOTOBOOTH STUDIO • FREE", cw / 2, ch / 2);
      ctx.restore();
    }

    // Highlight active editing slot (`activeSlotIndex`) with clear glowing border + badge
    if (state.activeSlotIndex >= 0 && frame.slots[state.activeSlotIndex]) {
      const s = frame.slots[state.activeSlotIndex];
      const rx = s.x * cw + 3;
      const ry = s.y * ch + 3;
      const rw = Math.max(8, s.w * cw - 6);
      const rh = Math.max(8, s.h * ch - 6);
      ctx.save();
      ctx.shadowColor = "rgba(236, 72, 153, 0.72)";
      ctx.shadowBlur = 14;
      ctx.strokeStyle = "#ec4899";
      ctx.lineWidth = 6;
      ctx.strokeRect(rx, ry, rw, rh);
      ctx.shadowBlur = 0;

      const label = `✏️ Ô ${state.activeSlotIndex + 1}`;
      ctx.font = "800 15px 'Be Vietnam Pro', 'Segoe UI', sans-serif";
      const tw = ctx.measureText(label).width;
      const bw = tw + 18;
      const bh = 26;
      const bx = rx + 6;
      const by = ry + 6;
      drawRoundedRectPath(ctx, bx, by, bw, bh, 13);
      ctx.fillStyle = "#ec4899";
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(label, bx + 9, by + bh / 2);
      ctx.restore();
    }
  }

  // ---------- Pointer Drag / Resize / Rotate / Delete for Stickers & Draggable Text Stamp ----------
  let lastFooterBox = null;
  let activeDrag = null; // { kind: 'sticker-move'|'sticker-transform'|'text-move'|'text-transform'|'pan', ... }
  let pointerMoved = false;

  function getCanvasNormCoords(e) {
    const rect = previewCanvas.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) {
      return { nx: 0.5, ny: 0.5, px: previewCanvas.width / 2, py: previewCanvas.height / 2 };
    }
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    return { nx, ny, px: nx * previewCanvas.width, py: ny * previewCanvas.height };
  }

  function rotateLocalPoint(dx, dy, rotDeg) {
    const rad = (Number(rotDeg || 0) * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    return { x: dx * cos - dy * sin, y: dx * sin + dy * cos };
  }

  function hitTestSelectionHandles(px, py, cx, cy, boxW, boxH, rotDeg) {
    const { visW, visH, scaleRatio } = getSelectionVisualBox(boxW, boxH);
    // 19 CSS px radius (= 38x38 CSS px touch zone >= 32x32px) picking strictly the closest handle!
    const hitRad = Math.max(19, 19 * scaleRatio);
    const delOff = rotateLocalPoint(visW / 2, -visH / 2, rotDeg);
    const trOff = rotateLocalPoint(visW / 2, visH / 2, rotDeg);
    const dDel = Math.hypot(px - (cx + delOff.x), py - (cy + delOff.y));
    const dTr = Math.hypot(px - (cx + trOff.x), py - (cy + trOff.y));
    if (dDel <= hitRad && dDel <= dTr) {
      return "delete";
    }
    if (dTr <= hitRad) {
      return "transform";
    }
    return null;
  }

  function isPointInsideRotatedBox(px, py, cx, cy, boxW, boxH, rotDeg, extraPadCss = 8) {
    const scaleRatio = getCanvasPxPerCssPx();
    const pad = extraPadCss * scaleRatio;
    const local = rotateLocalPoint(px - cx, py - cy, -Number(rotDeg || 0));
    return Math.abs(local.x) <= boxW / 2 + pad && Math.abs(local.y) <= boxH / 2 + pad;
  }

  function hitTestSticker(px, py) {
    const cw = previewCanvas.width;
    const ch = previewCanvas.height;
    for (let i = state.stickers.length - 1; i >= 0; i--) {
      const st = state.stickers[i];
      const sz = st.size * cw;
      if (isPointInsideRotatedBox(px, py, st.x * cw, st.y * ch, sz, sz, st.rotation || 0, 8)) {
        return st;
      }
    }
    return null;
  }

  function hitTestFooterStamp(px, py) {
    if (!lastFooterBox || !(state.footerText || "").trim()) return false;
    return isPointInsideRotatedBox(
      px,
      py,
      lastFooterBox.cx,
      lastFooterBox.cy,
      lastFooterBox.boxW,
      lastFooterBox.boxH,
      lastFooterBox.rotDeg,
      10
    );
  }

  previewCanvas.addEventListener("pointerdown", (e) => {
    if (state.frameSelectLocked) return;
    const { nx, ny, px, py } = getCanvasNormCoords(e);
    pointerMoved = false;
    const cw = previewCanvas.width;
    const ch = previewCanvas.height;

    // 1. Check on-canvas Delete / Resize+Rotate handles on currently selected Sticker FIRST!
    if (state.selectedStickerId) {
      const selSt = state.stickers.find((s) => s.id === state.selectedStickerId);
      if (selSt) {
        const sz = selSt.size * cw;
        const scx = selSt.x * cw;
        const scy = selSt.y * ch;
        const hType = hitTestSelectionHandles(px, py, scx, scy, sz, sz, selSt.rotation || 0);
        if (hType === "delete") {
          e.preventDefault();
          pointerMoved = true;
          state.stickers = state.stickers.filter((s) => s.id !== selSt.id);
          state.selectedStickerId = null;
          updateStickerControlsUI();
          renderPreview();
          return;
        }
        if (hType === "transform") {
          e.preventDefault();
          pointerMoved = true;
          activeDrag = {
            kind: "sticker-transform",
            st: selSt,
            cx: scx,
            cy: scy,
            startDist: Math.max(12, Math.hypot(px - scx, py - scy)),
            startSize: selSt.size,
            startAngle: Math.atan2(py - scy, px - scx),
            startRot: Number(selSt.rotation || 0),
          };
          try { previewCanvas.setPointerCapture(e.pointerId); } catch (_) {}
          return;
        }
      }
    }

    // 2. Check on-canvas Delete / Resize+Rotate handles on selected Text Stamp!
    if (state.footerSelected && lastFooterBox) {
      const hType = hitTestSelectionHandles(
        px,
        py,
        lastFooterBox.cx,
        lastFooterBox.cy,
        lastFooterBox.boxW,
        lastFooterBox.boxH,
        lastFooterBox.rotDeg
      );
      if (hType === "delete") {
        e.preventDefault();
        pointerMoved = true;
        state.footerText = "";
        state.footerSelected = false;
        if (footerCaptionInput) footerCaptionInput.value = "";
        syncFooterTextUI();
        renderPreview();
        return;
      }
      if (hType === "transform") {
        e.preventDefault();
        pointerMoved = true;
        activeDrag = {
          kind: "text-transform",
          cx: lastFooterBox.cx,
          cy: lastFooterBox.cy,
          startDist: Math.max(16, Math.hypot(px - lastFooterBox.cx, py - lastFooterBox.cy)),
          startScale: Number(state.footerScale || 1.0),
          startAngle: Math.atan2(py - lastFooterBox.cy, px - lastFooterBox.cx),
          startRot: Number(state.footerRotation || 0),
        };
        try { previewCanvas.setPointerCapture(e.pointerId); } catch (_) {}
        return;
      }
    }

    // 3. Hit-test Sticker body for smooth drag
    const hitSt = hitTestSticker(px, py);
    if (hitSt) {
      e.preventDefault();
      state.selectedStickerId = hitSt.id;
      state.footerSelected = false;
      setActiveSlotIndex(-1);
      activeDrag = {
        kind: "sticker-move",
        st: hitSt,
        offsetX: nx - hitSt.x,
        offsetY: ny - hitSt.y,
        startPx: px,
        startPy: py,
      };
      try { previewCanvas.setPointerCapture(e.pointerId); } catch (_) {}
      updateStickerControlsUI();
      renderPreview();
      return;
    }

    // 4. Hit-test Draggable Text Stamp body
    if (hitTestFooterStamp(px, py)) {
      e.preventDefault();
      state.footerSelected = true;
      state.selectedStickerId = null;
      setActiveSlotIndex(-1);
      activeDrag = {
        kind: "text-move",
        offsetX: nx - Number(state.footerX ?? 0.5),
        offsetY: ny - Number(state.footerY ?? 0.5),
        startPx: px,
        startPy: py,
      };
      try { previewCanvas.setPointerCapture(e.pointerId); } catch (_) {}
      updateStickerControlsUI();
      renderPreview();
      return;
    }

    // 5. Slot Pan Mode
    if (state.panMode) {
      const frame = getSelectedFrame();
      if (frame && frame.slots) {
        const hitIdx = frame.slots.findIndex(
          (s) => nx >= s.x && nx <= s.x + s.w && ny >= s.y && ny <= s.y + s.h
        );
        const slotObj = hitIdx !== -1 ? state.selectedSlotPhotos[hitIdx] : null;
        if (hitIdx !== -1 && slotObj && slotObj.photoId) {
          e.preventDefault();
          state.activeCropSlotIdx = hitIdx;
          const c = getSlotCrop(hitIdx);
          activeDrag = {
            kind: "pan",
            idx: hitIdx,
            startX: nx,
            startY: ny,
            origOx: c.offset_x,
            origOy: c.offset_y,
          };
          try { previewCanvas.setPointerCapture(e.pointerId); } catch (_) {}
          updateSlotCropBarUI();
          return;
        }
      }
    }

    if (state.selectedStickerId || state.footerSelected) {
      state.selectedStickerId = null;
      state.footerSelected = false;
      updateStickerControlsUI();
      renderPreview();
    }
  });

  previewCanvas.addEventListener("pointermove", (e) => {
    if (!activeDrag) return;
    e.preventDefault();
    const { nx, ny, px, py } = getCanvasNormCoords(e);

    if (activeDrag.kind === "sticker-move") {
      if (Math.hypot(px - activeDrag.startPx, py - activeDrag.startPy) > 3) pointerMoved = true;
      activeDrag.st.x = Math.max(0.04, Math.min(0.96, nx - activeDrag.offsetX));
      activeDrag.st.y = Math.max(0.04, Math.min(0.96, ny - activeDrag.offsetY));
      renderPreview();
      return;
    }
    if (activeDrag.kind === "sticker-transform") {
      pointerMoved = true;
      const dist = Math.max(12, Math.hypot(px - activeDrag.cx, py - activeDrag.cy));
      const ratio = dist / activeDrag.startDist;
      activeDrag.st.size = Math.max(0.06, Math.min(0.35, activeDrag.startSize * ratio));
      const ang = Math.atan2(py - activeDrag.cy, px - activeDrag.cx);
      let deg = activeDrag.startRot + ((ang - activeDrag.startAngle) * 180) / Math.PI;
      while (deg > 180) deg -= 360;
      while (deg < -180) deg += 360;
      activeDrag.st.rotation = Math.round(deg);
      updateStickerControlsUI();
      renderPreview();
      return;
    }
    if (activeDrag.kind === "text-move") {
      if (Math.hypot(px - activeDrag.startPx, py - activeDrag.startPy) > 3) pointerMoved = true;
      state.footerX = Math.max(0.06, Math.min(0.94, nx - activeDrag.offsetX));
      state.footerY = Math.max(0.04, Math.min(0.96, ny - activeDrag.offsetY));
      renderPreview();
      return;
    }
    if (activeDrag.kind === "text-transform") {
      pointerMoved = true;
      const dist = Math.max(16, Math.hypot(px - activeDrag.cx, py - activeDrag.cy));
      const ratio = dist / activeDrag.startDist;
      state.footerScale = Math.max(0.6, Math.min(2.2, Number((activeDrag.startScale * ratio).toFixed(2))));
      const ang = Math.atan2(py - activeDrag.cy, px - activeDrag.cx);
      let deg = activeDrag.startRot + ((ang - activeDrag.startAngle) * 180) / Math.PI;
      while (deg > 180) deg -= 360;
      while (deg < -180) deg += 360;
      state.footerRotation = Math.round(deg);
      renderPreview();
      return;
    }
    if (activeDrag.kind === "pan") {
      pointerMoved = true;
      const c = getSlotCrop(activeDrag.idx);
      c.offset_x = Math.max(-1, Math.min(1, activeDrag.origOx + (nx - activeDrag.startX) * 3.0));
      c.offset_y = Math.max(-1, Math.min(1, activeDrag.origOy + (ny - activeDrag.startY) * 3.0));
      renderPreview();
    }
  });

  function endStickerDrag(e) {
    if (activeDrag) {
      try {
        previewCanvas.releasePointerCapture(e.pointerId);
      } catch (_) {}
      activeDrag = null;
    }
  }
  previewCanvas.addEventListener("pointerup", endStickerDrag);
  previewCanvas.addEventListener("pointercancel", endStickerDrag);

  previewCanvas.addEventListener("click", (e) => {
    if (state.frameSelectLocked) return;
    if (pointerMoved) return;
    const { nx, ny, px, py } = getCanvasNormCoords(e);
    if (hitTestSticker(px, py) || hitTestFooterStamp(px, py)) return;

    const frame = getSelectedFrame();
    if (!frame || !frame.slots.length) return;
    ensureSelectedSlotArrayLength(frame.slots.length);
    const hitIdx = frame.slots.findIndex(
      (s) => nx >= s.x && nx <= s.x + s.w && ny >= s.y && ny <= s.y + s.h
    );
    // Allow clicking ANY valid slot (filled OR empty) in 0..frame.slots.length-1!
    if (hitIdx === -1) {
      setActiveSlotIndex(-1);
      state.activeCropSlotIdx = -1;
      updateSlotCropBarUI();
      previewHint.textContent = "💡 Bấm vào 1 ô trên khung để thay ảnh, căn chỉnh Zoom/Crop hoặc đổi vị trí • Kéo Sticker trực tiếp";
      renderPhotos();
      renderPreview();
      return;
    }

    const clickedSlot = state.selectedSlotPhotos[hitIdx];
    state.activeCropSlotIdx = clickedSlot && clickedSlot.photoId ? hitIdx : -1;
    updateSlotCropBarUI();

    if (state.panMode) return;

    if (state.activeSlotIndex === -1) {
      setActiveSlotIndex(hitIdx);
      previewHint.textContent = `✏️ Đang chọn Ô #${hitIdx + 1} — bấm ảnh bất kỳ bên dưới để thay vào Ô #${hitIdx + 1}, hoặc bấm ô khác trên khung để đổi chỗ!`;
      renderPhotos();
      renderPreview();
    } else if (state.activeSlotIndex === hitIdx) {
      setActiveSlotIndex(-1);
      previewHint.textContent = "💡 Bấm vào 1 ô trên khung để thay ảnh, căn chỉnh Zoom/Crop hoặc đổi vị trí • Kéo Sticker trực tiếp";
      renderPhotos();
      renderPreview();
    } else {
      const a = state.activeSlotIndex;
      const b = hitIdx;
      swapSlots(a, b);
      setActiveSlotIndex(-1);
      state.activeCropSlotIdx = b;
      updateSlotCropBarUI();
      previewHint.textContent = `✅ Đã đổi vị trí Ô #${a + 1} và Ô #${b + 1}!`;
      renderPhotos();
      renderPreview();
    }
  });

  // ---------- Export Button, Screen 8 QR Result & Album Modal ----------
  function updateExportButton() {
    const needed = getRequiredSlotCount();
    const count = getFilledSlotCount(needed);
    const frame = getSelectedFrame();
    const session = getSelectedSession();

    if (state.exporting) {
      btnExport.disabled = true;
      btnExport.textContent = "⏳ Đang ghép ảnh siêu nét & tạo video kỷ niệm...";
      return;
    }
    if (!frame || !session) {
      btnExport.disabled = true;
      btnExport.textContent = "Chụp/Tải ảnh & chọn khung";
      return;
    }
    if (frame && isFrameLocked(frame)) {
      btnExport.disabled = false;
      btnExport.textContent = `🔒 Thanh toán VietQR (${getEffectivePrice(frame).toLocaleString("vi-VN")}đ) để xuất`;
      return;
    }
    const reqPkgSlotsBtn = getRequiredPackageSlots();
    if (reqPkgSlotsBtn > 0 && needed !== reqPkgSlotsBtn) {
      btnExport.disabled = true;
      btnExport.textContent = `Chọn khung đúng ${reqPkgSlotsBtn} ô theo gói`;
      return;
    }
    if (count !== needed) {
      btnExport.disabled = true;
      btnExport.textContent =
        count < needed
          ? `Chọn thêm ${needed - count} ảnh nữa (${count}/${needed})`
          : `Chỉ chọn đúng ${needed} ảnh (${count}/${needed})`;
      return;
    }
    btnExport.disabled = false;
    btnExport.textContent = state.lastExportFailed ? "🔄 Thử tạo lại QR →" : "✨ Hoàn tất & Nhận QR →";
  }

  function updateS8PrintBox(job) {
    if (!s8PrepaidBadge || !btnS8BuyMorePrint) return;
    if (job && job.status !== "cancelled" && ["paid", "free_mode"].includes(job.payment_status)) {
      const code = job.print_code ? `#${job.print_code}` : "";
      const copies = Number(job.copies || 1);
      s8PrepaidBadge.textContent =
        job.payment_status === "free_mode"
          ? `✅ Đã đăng ký ${copies} bản in (FREE) • Đã vào hàng chờ in • Mã đơn ${code}`
          : `✅ Đã thanh toán ${copies} bản in • Đã vào hàng chờ in • Mã đơn ${code}`;
      s8PrepaidBadge.classList.remove("hidden");
      btnS8BuyMorePrint.classList.add("hidden");
    } else {
      s8PrepaidBadge.classList.add("hidden");
      btnS8BuyMorePrint.classList.remove("hidden");
    }
  }

  function stopS8VideoPolling() {
    if (s8VideoPollTimer) {
      clearTimeout(s8VideoPollTimer);
      s8VideoPollTimer = null;
    }
  }

  function showScreen8WithData(data) {
    stopS8VideoPolling();
    stopS8AutoResetTimer();
    state.s8CompletedData = data;
    const scode = data.session_code || (data.session && data.session.session_code) || "photobooth";
    const dlUrl = safeUrl(data.download_url) || "";
    const dlName = data.download_filename || `${scode}_final.png`;

    if (s8ResultImg) {
      s8ResultImg.crossOrigin = "anonymous";
      s8ResultImg.src = safeUrl(data.image_url) || data.image_url || "";
    }
    if (s8QrImg) s8QrImg.src = data.qr_data_uri || "";
    if (s8QrUrl) s8QrUrl.textContent = data.qr_url || "";
    if (btnS8DirectDownload) {
      btnS8DirectDownload.dataset.downloadUrl = dlUrl;
      btnS8DirectDownload.dataset.filename = dlName;
      btnS8DirectDownload.disabled = !dlUrl;
    }

    const applyVideoReady = (d) => {
      const vStatus = String(d.video_status || "").toLowerCase();
      if (vStatus === "no_video") {
        if (btnS8VideoDownload) {
          btnS8VideoDownload.dataset.downloadUrl = "";
          btnS8VideoDownload.classList.add("hidden");
        }
        if (tabS8Gif) tabS8Gif.classList.add("hidden");
        return true; // Stop polling cleanly — no dead video link
      }
      const vidDl = safeUrl(d.video_download_url || d.process_video_download_url || d.mp4_download_url || d.gif_download_url);
      const vidMime = String(d.video_mime_type || "").toLowerCase();
      const vidExt = vidMime.includes("webm")
        ? "webm"
        : vidMime.includes("gif")
          ? "gif"
          : (d.video_download_url || d.mp4_download_url)
            ? "mp4"
            : "gif";
      if (btnS8VideoDownload) {
        if (vidDl) {
          btnS8VideoDownload.dataset.downloadUrl = vidDl;
          btnS8VideoDownload.dataset.filename = `${scode}_video.${vidExt}`;
          btnS8VideoDownload.disabled = false;
          btnS8VideoDownload.classList.remove("hidden");
        } else {
          btnS8VideoDownload.dataset.downloadUrl = "";
          btnS8VideoDownload.classList.add("hidden");
        }
      }
      if (d.gif_url && s8GifImg && tabS8Gif) {
        s8GifImg.src = safeUrl(d.gif_url) || d.gif_url;
        tabS8Gif.classList.remove("hidden");
      } else if (tabS8Gif) {
        tabS8Gif.classList.add("hidden");
      }
      return Boolean(vidDl);
    };

    // Default to photo tab on Screen 8
    if (tabS8Photo) tabS8Photo.classList.add("active");
    if (tabS8Gif) tabS8Gif.classList.remove("active");
    if (s8ResultImg) s8ResultImg.classList.remove("hidden");
    if (s8GifImg) s8GifImg.classList.add("hidden");

    const hasVideoNow = applyVideoReady(data);
    updateS8PrintBox(data.print_job || null);

    // Non-blocking recursive setTimeout background poll for FFmpeg video (ZERO setInterval overlap, pauses when tab hidden)
    const tok = data.session_token || data.export_id || state.boothToken;
    if (!hasVideoNow && data.video_processing && tok) {
      let tries = 0;
      const pollVideoOnce = async () => {
        s8VideoPollTimer = null;
        if (state.currentScreen !== 8 || tries >= 10) {
          stopS8VideoPolling();
          return;
        }
        if (!document.hidden) {
          tries += 1;
          try {
            const vr = await fetchWithTimeout(`/api/exports/${encodeURIComponent(tok)}`, { cache: "no-store" }, 12000);
            if (vr.ok) {
              const vd = await vr.json();
              if (applyVideoReady(vd)) {
                stopS8VideoPolling();
                return;
              }
            }
          } catch (_) {}
        }
        if (state.currentScreen === 8 && tries < 10) {
          s8VideoPollTimer = setTimeout(pollVideoOnce, 4000);
        }
      };
      s8VideoPollTimer = setTimeout(pollVideoOnce, 4000);
    }
  }

  if (btnS8DirectDownload) {
    btnS8DirectDownload.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const url = btnS8DirectDownload.dataset.downloadUrl || (state.s8CompletedData && state.s8CompletedData.download_url) || "";
      const fn = btnS8DirectDownload.dataset.filename || "photobooth_final.png";
      downloadVerifiedFile(url, fn, btnS8DirectDownload);
    });
  }

  if (btnS8VideoDownload) {
    btnS8VideoDownload.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const url = btnS8VideoDownload.dataset.downloadUrl || "";
      const fn = btnS8VideoDownload.dataset.filename || "photobooth_video.mp4";
      downloadVerifiedFile(url, fn, btnS8VideoDownload);
    });
  }

  if (tabS8Photo) {
    tabS8Photo.addEventListener("click", (e) => {
      e.preventDefault();
      tabS8Photo.classList.add("active");
      if (tabS8Gif) tabS8Gif.classList.remove("active");
      if (s8ResultImg) s8ResultImg.classList.remove("hidden");
      if (s8GifImg) s8GifImg.classList.add("hidden");
    });
  }
  if (tabS8Gif) {
    tabS8Gif.addEventListener("click", (e) => {
      e.preventDefault();
      tabS8Gif.classList.add("active");
      if (tabS8Photo) tabS8Photo.classList.remove("active");
      if (s8GifImg) s8GifImg.classList.remove("hidden");
      if (s8ResultImg) s8ResultImg.classList.add("hidden");
    });
  }

  if (btnS8FinishHome) {
    btnS8FinishHome.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      stopS8VideoPolling();
      stopBuyMorePolling();
      stopScreen5Polling();
      stopS8AutoResetTimer();
      resetKioskToWelcome();
    });
  }

  // ---------- Screen 8: Buy More Print Packages (Pay-to-Print Popup) ----------
  function closeBuyMorePrintModal() {
    stopBuyMorePolling();
    state.buyMoreJobId = null;
    s8ResetPaused = false;
    if (buyMorePrintModal) buyMorePrintModal.classList.add("hidden");
    if (buyMorePrintStepSelect) buyMorePrintStepSelect.classList.remove("hidden");
    if (buyMorePrintStepQr) buyMorePrintStepQr.classList.add("hidden");
  }

  function renderBuyMorePrintOptions() {
    if (!buyMorePrintOptions) return;
    buyMorePrintOptions.replaceChildren();
    const list = state.printPackages.length ? state.printPackages : [];
    if (!list.length) {
      buyMorePrintOptions.appendChild(createEmptyState("Chưa có gói in nào khả dụng", ""));
      return;
    }
    if (!state.buyMoreSelectedPrintId || !list.some((p) => p.id === state.buyMoreSelectedPrintId)) {
      state.buyMoreSelectedPrintId = list[0].id;
    }
    list.forEach((pp) => {
      const isSelected = pp.id === state.buyMoreSelectedPrintId;
      const eff = getPrintPackageEffectivePrice(pp);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "buy-print-opt-btn" + (isSelected ? " active" : "");

      const left = document.createElement("div");
      const nameDiv = document.createElement("div");
      nameDiv.style.fontWeight = "800";
      nameDiv.textContent = `🖨️ ${pp.name} (${pp.copies} bản)`;
      const descDiv = document.createElement("div");
      descDiv.style.fontSize = "12px";
      descDiv.style.opacity = "0.78";
      descDiv.textContent = pp.description || "In ảnh giấy siêu nét lấy tại quầy";
      left.append(nameDiv, descDiv);

      const priceEl = document.createElement("strong");
      priceEl.textContent = !state.pricingEnabled || eff <= 0 ? "FREE" : `${eff.toLocaleString("vi-VN")}đ`;

      btn.append(left, priceEl);
      btn.addEventListener("click", () => {
        state.buyMoreSelectedPrintId = pp.id;
        renderBuyMorePrintOptions();
      });
      buyMorePrintOptions.appendChild(btn);
    });

    if (btnConfirmBuyMorePrint) {
      const sel = list.find((p) => p.id === state.buyMoreSelectedPrintId) || list[0];
      const eff = getPrintPackageEffectivePrice(sel);
      btnConfirmBuyMorePrint.textContent =
        !state.pricingEnabled || eff <= 0
          ? `🖨️ Gửi lệnh in ngay (${sel.copies} bản • FREE)`
          : `💳 Tạo mã QR thanh toán (${eff.toLocaleString("vi-VN")}đ)`;
    }
  }

  async function checkBuyMorePrintStatus() {
    if (!state.buyMoreJobId || buyMorePollInFlight) return;
    buyMorePollInFlight = true;
    try {
      const res = await fetchWithTimeout(
        `/api/print-jobs/${encodeURIComponent(state.buyMoreJobId)}/status`,
        { cache: "no-store" },
        8000
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      buyMorePollFailCount = 0;
      const d = await res.json();
      if (d.unlocked && d.print_job) {
        stopBuyMorePolling();
        if (buyMoreQrStatusPill) {
          buyMoreQrStatusPill.textContent = `✅ Đã thanh toán • Đang chờ in #${d.print_job.print_code}`;
          buyMoreQrStatusPill.classList.add("ready");
        }
        setTimeout(() => {
          closeBuyMorePrintModal();
          updateS8PrintBox(d.print_job);
          showToast(`🎉 Đã thanh toán • Đang chờ in #${d.print_job.print_code}!`);
        }, 1000);
      } else if (buyMoreQrStatusPill) {
        buyMoreQrStatusPill.textContent = "⏳ Đang chờ thanh toán (tự kiểm tra mỗi 3 giây)...";
      }
    } catch (_) {
      buyMorePollFailCount += 1;
      if (buyMorePollFailCount >= MAX_POLL_RETRIES) {
        stopBuyMorePolling();
        if (buyMoreQrStatusPill) {
          buyMoreQrStatusPill.textContent = "⚠️ Mất kết nối mạng — hãy đóng mở lại hoặc báo nhân viên quầy xác nhận.";
        }
      } else if (buyMoreQrStatusPill) {
        buyMoreQrStatusPill.textContent = `⚠️ Mạng chậm, đang thử lại (${buyMorePollFailCount}/${MAX_POLL_RETRIES})...`;
      }
    } finally {
      buyMorePollInFlight = false;
    }
  }

  if (btnS8BuyMorePrint) {
    btnS8BuyMorePrint.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      s8ResetPaused = true;
      await Promise.all([fetchModes(), fetchPrintPackages()]);
      renderBuyMorePrintOptions();
      if (buyMorePrintStepSelect) buyMorePrintStepSelect.classList.remove("hidden");
      if (buyMorePrintStepQr) buyMorePrintStepQr.classList.add("hidden");
      if (buyMorePrintModal) buyMorePrintModal.classList.remove("hidden");
    });
  }

  if (btnCloseBuyMorePrint) btnCloseBuyMorePrint.addEventListener("click", closeBuyMorePrintModal);
  if (buyMorePrintModal) {
    buyMorePrintModal.addEventListener("click", (e) => {
      if (e.target === buyMorePrintModal) closeBuyMorePrintModal();
    });
  }

  if (btnCopyBuyMoreCode) {
    btnCopyBuyMoreCode.addEventListener("click", async () => {
      const code = buyMoreQrOrderCode ? buyMoreQrOrderCode.textContent.trim() : "";
      if (!code) return;
      try {
        await navigator.clipboard.writeText(code);
        showToast(`📋 Đã copy nội dung CK: ${code}`);
      } catch (_) {
        showToast(`Nội dung CK: ${code}`);
      }
    });
  }

  if (btnConfirmBuyMorePrint) {
    btnConfirmBuyMorePrint.addEventListener("click", async () => {
      if (state.submittingPrint) return;
      const token = (state.s8CompletedData && state.s8CompletedData.session_token) || state.boothToken;
      if (!token) {
        showToast("❌ Không tìm thấy phiên chụp để gửi lệnh in.");
        return;
      }
      const sel = state.printPackages.find((p) => p.id === state.buyMoreSelectedPrintId) || state.printPackages[0];
      if (!sel) {
        showToast("⚠️ Vui lòng chọn một gói in.");
        return;
      }

      state.submittingPrint = true;
      btnConfirmBuyMorePrint.disabled = true;
      btnConfirmBuyMorePrint.textContent = "⏳ Đang tạo yêu cầu in...";
      try {
        const res = await fetchWithTimeout(`/api/sessions/${encodeURIComponent(token)}/request-print`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ print_package_id: sel.id, copies: sel.copies }),
        }, 10000);
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || "Không thể gửi yêu cầu in.");

        if (data.requires_payment && data.order && data.payment && data.print_job) {
          state.buyMoreJobId = data.print_job.id;
          buyMorePollFailCount = 0;
          buyMorePollInFlight = false;
          if (buyMoreQrImg) buyMoreQrImg.src = safeUrl(data.payment.qr_image_url) || data.payment.qr_image_url;
          if (buyMoreQrBank) buyMoreQrBank.textContent = data.payment.bank_id || "BIDV";
          if (buyMoreQrAccountNo) buyMoreQrAccountNo.textContent = data.payment.account_no || "-";
          if (buyMoreQrAccountName) buyMoreQrAccountName.textContent = data.payment.account_name || "-";
          if (buyMoreQrAmount) buyMoreQrAmount.textContent = `${Number(data.order.amount || 0).toLocaleString("vi-VN")}đ`;
          if (buyMoreQrOrderCode) buyMoreQrOrderCode.textContent = data.order.order_code || "";
          if (buyMoreQrStatusPill) {
            buyMoreQrStatusPill.textContent = "⏳ Đang chờ thanh toán (tự kiểm tra mỗi 3 giây)...";
            buyMoreQrStatusPill.classList.remove("ready");
          }
          if (buyMorePrintStepSelect) buyMorePrintStepSelect.classList.add("hidden");
          if (buyMorePrintStepQr) buyMorePrintStepQr.classList.remove("hidden");
          scheduleBuyMorePoll(3000);
        } else {
          closeBuyMorePrintModal();
          updateS8PrintBox(data.print_job);
          showToast(`🖨️ Đã đẩy vào Hàng chờ in • Mã đơn #${data.print_code || (data.print_job && data.print_job.print_code) || ""}!`);
        }
      } catch (err) {
        const msg = err && err.name === "AbortError" ? "Kết nối chậm, vui lòng thử lại!" : err.message;
        showToast("❌ " + msg);
      } finally {
        state.submittingPrint = false;
        btnConfirmBuyMorePrint.disabled = false;
        renderBuyMorePrintOptions();
      }
    });
  }

  function showExportModalWithData(data, titleText = "🎉 Ảnh & Video kỷ niệm đã sẵn sàng!") {
    exportModalTitle.textContent = titleText;
    const isExpired = Boolean(data.storage_expired || data.storage_available === false);
    const scode = data.session_code || data.export_id || "photobooth";
    const dlName = data.download_filename || `${scode}_final.png`;

    exportResultImg.crossOrigin = "anonymous";
    exportResultImg.src = isExpired ? "" : (safeUrl(data.image_url) || data.image_url || "");
    exportQrImg.src = data.qr_data_uri || "";
    exportQrUrl.textContent = data.qr_url || "";

    if (btnDirectDownload) {
      btnDirectDownload.dataset.downloadUrl = isExpired ? "" : (safeUrl(data.download_url) || "");
      btnDirectDownload.dataset.filename = dlName;
      btnDirectDownload.disabled = isExpired || !btnDirectDownload.dataset.downloadUrl;
      btnDirectDownload.textContent = isExpired ? "⚠️ File đã hết hạn lưu trữ" : "⬇️ Tải ảnh gốc siêu nét";
    }

    tabExportPhoto.classList.add("active");
    tabExportGif.classList.remove("active");
    exportResultImg.classList.remove("hidden");
    exportGifImg.classList.add("hidden");

    if (exportSizePill) {
      exportSizePill.textContent = isExpired
        ? "⚠️ File đã hết hạn lưu trữ"
        : "✓ Ảnh gốc siêu nét & Video kỷ niệm";
    }
    if (exportExpiryBadge) {
      exportExpiryBadge.textContent = "⏳ Link có hiệu lực 24 giờ";
    }

    const mp4Url = safeUrl(data.mp4_download_url || data.process_video_download_url);
    if (btnMp4Download) {
      if (mp4Url) {
        btnMp4Download.dataset.downloadUrl = mp4Url;
        btnMp4Download.dataset.filename = `${scode}_video.mp4`;
        btnMp4Download.disabled = false;
        btnMp4Download.classList.remove("hidden");
      } else {
        btnMp4Download.dataset.downloadUrl = "";
        btnMp4Download.classList.add("hidden");
      }
    }

    const gifDl = safeUrl(data.gif_download_url);
    if (data.gif_url && gifDl) {
      exportGifImg.src = safeUrl(data.gif_url) || data.gif_url;
      tabExportGif.classList.remove("hidden");
      if (btnGifDownload) {
        btnGifDownload.dataset.downloadUrl = gifDl;
        btnGifDownload.dataset.filename = `${scode}_video.gif`;
        btnGifDownload.disabled = false;
        btnGifDownload.classList.remove("hidden");
      }
    } else {
      tabExportGif.classList.add("hidden");
      if (btnGifDownload) {
        btnGifDownload.dataset.downloadUrl = "";
        btnGifDownload.classList.add("hidden");
      }
    }

    exportModal.classList.remove("hidden");
  }

  if (btnDirectDownload) {
    btnDirectDownload.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      downloadVerifiedFile(
        btnDirectDownload.dataset.downloadUrl || "",
        btnDirectDownload.dataset.filename || "photobooth_final.png",
        btnDirectDownload
      );
    });
  }
  if (btnMp4Download) {
    btnMp4Download.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      downloadVerifiedFile(
        btnMp4Download.dataset.downloadUrl || "",
        btnMp4Download.dataset.filename || "photobooth_video.mp4",
        btnMp4Download
      );
    });
  }
  if (btnGifDownload) {
    btnGifDownload.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      downloadVerifiedFile(
        btnGifDownload.dataset.downloadUrl || "",
        btnGifDownload.dataset.filename || "photobooth_video.gif",
        btnGifDownload
      );
    });
  }

  tabExportPhoto.addEventListener("click", () => {
    tabExportPhoto.classList.add("active");
    tabExportGif.classList.remove("active");
    exportResultImg.classList.remove("hidden");
    exportGifImg.classList.add("hidden");
  });

  tabExportGif.addEventListener("click", () => {
    tabExportGif.classList.add("active");
    tabExportPhoto.classList.remove("active");
    exportGifImg.classList.remove("hidden");
    exportResultImg.classList.add("hidden");
  });

  async function submitCompleteExport({ autoTriggered = false, retryCount = 0 } = {}) {
    // Guard #2: Strict single-flight lock preventing duplicate /complete calls at 00:00 or double-click
    if (
      state.sessionPhase === SESSION_PHASE.COMPLETING ||
      state.sessionPhase === SESSION_PHASE.DONE ||
      isCompleting ||
      state.exporting
    ) {
      return false;
    }

    const frame = getSelectedFrame();
    const session = getSelectedSession();
    if (frame && isFrameLocked(frame)) {
      if (!autoTriggered) openVietqrForFrame(frame);
      return false;
    }
    const needed = getRequiredSlotCount();
    const reqPkgSlots = getRequiredPackageSlots();
    if (reqPkgSlots > 0 && frame && needed !== reqPkgSlots) {
      if (!autoTriggered) {
        showToast(`⚠️ Gói của bạn là ${reqPkgSlots} ảnh — không thể xuất khung ${needed} ô! Hãy chọn đúng khung ${reqPkgSlots} ô.`);
      }
      return false;
    }
    // Guard #3: Never submit /complete when selected slot count !== required slot count
    ensureSelectedSlotArrayLength(needed);
    const filledCount = getFilledSlotCount(needed);
    if (!frame || !session || filledCount !== needed) {
      if (!autoTriggered) {
        showToast(`⚠️ Vui lòng chọn đủ ${needed} ảnh cho tất cả các ô trước khi ghép khung (${filledCount}/${needed})!`);
      }
      return false;
    }

    setSessionPhase(SESSION_PHASE.COMPLETING);
    setButtonBusy(
      btnExport,
      true,
      autoTriggered
        ? "Hết giờ — Đang tự động ghép ảnh & chuyển sang mã QR..."
        : "Đang ghép ảnh & tạo mã QR, vui lòng đợi..."
    );

    let shouldAutoRetry = false;
    try {
      const allPhotoNames = (session.photos || []).map((p) => p.filename).filter(Boolean);
      const selectedPhotoIds = [];
      const selectedPhotoIndices = [];
      const cropsPayload = [];
      for (let i = 0; i < needed; i++) {
        const slot = state.selectedSlotPhotos[i] || createEmptySlotEntry();
        const pid = slot.photoId || "";
        selectedPhotoIds.push(pid);
        selectedPhotoIndices.push(allPhotoNames.indexOf(pid));
        cropsPayload.push({
          zoom: Number(slot.zoom || 1.0),
          offset_x: Number(slot.offset_x || 0.0),
          offset_y: Number(slot.offset_y || 0.0),
        });
      }

      const endpoint = state.boothToken
        ? `/api/sessions/${encodeURIComponent(state.boothToken)}/complete`
        : "/api/export";

      const buildCompleteBody = (includeInlineDataUrls) => {
        const { photoUrls, photoDataUrls } = collectPhotoFallbackPayloads(
          [...selectedPhotoIds, ...allPhotoNames],
          includeInlineDataUrls
        );
        return JSON.stringify({
          session_id: session.id,
          frame_id: frame.id,
          photos: selectedPhotoIds,
          selected_photo_ids: selectedPhotoIds,
          selected_photo_indices: selectedPhotoIndices,
          all_photos: allPhotoNames,
          photo_urls: photoUrls,
          photo_data_urls: photoDataUrls,
          filter: state.previewFilter,
          footer_text: state.footerText.trim(),
          footer_color: state.footerColor,
          footer_bg_mode: state.footerBgMode || "transparent",
          footer_x: Number(state.footerX ?? 0.5),
          footer_y: Number(state.footerY ?? 0.5),
          footer_scale: Number(state.footerScale || 1.0),
          footer_rotation: Number(state.footerRotation || 0),
          stickers: state.stickers.map((s) => ({
            type: s.type,
            x: Number(s.x),
            y: Number(s.y),
            size: Number(s.size),
            rotation: Number(s.rotation || 0),
          })),
          slot_crops: cropsPayload,
          order_code: state.activeOrderCodeByFrame[frame.id] || null,
        });
      };

      // 90s ceiling for cold-start safety on Render Free; NEVER resets capturedPhotos before 200 OK!
      let res = await fetchWithTimeout(
        endpoint,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: buildCompleteBody(false),
        },
        90000
      );

      // Transparent Render-restart recovery: if ephemeral local CAM_*.jpg vanished (404/410 or X-Photo-Fallback-Needed),
      // immediately resend with direct base64 `photo_data_urls` from capturedPhotos/imageCache!
      if (
        res.status === 404 ||
        res.status === 410 ||
        res.headers.get("X-Photo-Fallback-Needed") === "1"
      ) {
        const { photoDataUrls: recoveryMap } = collectPhotoFallbackPayloads([...selectedPhotoIds, ...allPhotoNames], true);
        const hasAnyInline = selectedPhotoIds.some((fn) => Boolean(recoveryMap[fn]));
        if (hasAnyInline) {
          setButtonBusy(btnExport, true, "Đang đồng bộ lại ảnh lên máy chủ & tạo mã QR...");
          res = await fetchWithTimeout(
            endpoint,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: buildCompleteBody(true),
            },
            90000
          );
        }
      }
      if (handleAuthFailure(res.status)) return false;
      if (res.status === 402) {
        openVietqrForFrame(frame);
        return false;
      }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(data.detail || `Không thể xuất ảnh (HTTP ${res.status})`);
        err.httpStatus = res.status;
        throw err;
      }

      if (data.session) {
        state.boothSession = data.session;
      }
      // Clean per-token sessionStorage caches right AFTER 200 OK so next customer never inherits old data
      clearAllStoredSessionPhotos();
      clearAllFrameSelectDeadlines();
      state.lastExportFailed = false;
      setSessionPhase(SESSION_PHASE.DONE);
      syncBoothStepperUI();
      showScreen8WithData(data);
      goToScreen(8);
      fetchAlbum();
      return true;
    } catch (err) {
      if (state.currentScreen === 7) {
        state.sessionPhase = SESSION_PHASE.SELECTING_FRAME;
      }
      const status = Number((err && err.httpStatus) || 0);
      const isWakeup502 = status === 502 || status === 503;
      const isTransient = !status || status >= 500 || (err && err.name === "AbortError");
      if (retryCount < 1 && (isWakeup502 || (autoTriggered && isTransient)) && state.currentScreen === 7) {
        shouldAutoRetry = true;
        showToast("⏳ Máy chủ vừa thức dậy (502/503) — đang tự động thử tạo lại QR thêm 1 lần...");
      } else {
        state.lastExportFailed = true;
        const msg =
          err && err.name === "AbortError"
            ? "Ghép ảnh quá thời gian (90 giây) — ảnh của bạn vẫn giữ nguyên, hãy bấm Thử tạo lại QR!"
            : (err && err.message) || "Không thể ghép ảnh, hãy bấm Thử tạo lại QR!";
        showToast("❌ " + msg);
      }
      return false;
    } finally {
      isCompleting = false;
      state.exporting = false;
      if (state.sessionPhase === SESSION_PHASE.COMPLETING && state.currentScreen === 7) {
        state.sessionPhase = SESSION_PHASE.SELECTING_FRAME;
        if (!frameSelectTimeoutHandled) {
          setFrameStudioEditingLocked(false);
        }
      }
      setButtonBusy(btnExport, false);
      updateExportButton();
      if (shouldAutoRetry && state.currentScreen === 7) {
        setTimeout(() => {
          if (!isCompleting && !state.exporting && state.currentScreen === 7) {
            submitCompleteExport({ autoTriggered, retryCount: retryCount + 1 });
          }
        }, 1800);
      }
    }
  }

  if (btnExport) {
    btnExport.addEventListener("click", async (e) => {
      e.preventDefault();
      await submitCompleteExport({ autoTriggered: false });
    });
  }

  btnCloseExportModal.addEventListener("click", () => exportModal.classList.add("hidden"));
  exportModal.addEventListener("click", (e) => {
    if (e.target === exportModal) exportModal.classList.add("hidden");
  });

  // ---------- My Album Modal ----------
  function buildAlbumExpiredPlaceholder(label = "File đã hết hạn lưu trữ") {
    const box = document.createElement("div");
    box.className = "album-expired-box";
    const icon = document.createElement("div");
    icon.style.fontSize = "28px";
    icon.textContent = "🗂️";
    const badge = document.createElement("span");
    badge.className = "album-expired-badge";
    badge.textContent = label;
    box.append(icon, badge);
    return box;
  }

  function renderAlbumGrid() {
    albumGrid.replaceChildren();
    if (!state.album.length) {
      albumGrid.appendChild(
        createEmptyState(
          "Album của bạn chưa có ảnh nào",
          'Sau khi bấm "Hoàn tất & Nhận QR", toàn bộ ảnh gốc siêu nét và video kỷ niệm sẽ tự động lưu tại đây!'
        )
      );
      return;
    }

    state.album.forEach((item) => {
      const dt = (item.created_at || "").replace("T", " • ");
      const isExpired = Boolean(item.storage_expired || item.storage_available === false);
      const statusLabel = item.storage_status_label || "File đã hết hạn lưu trữ";
      const sessionCode = item.session_code || "";
      const downloadFilename = item.download_filename || `${sessionCode || item.export_id}_final.png`;

      const card = document.createElement("div");
      card.className = "album-card" + (isExpired ? " expired" : "");

      const thumb = document.createElement("div");
      thumb.className = "album-thumb" + (isExpired ? " is-expired" : "");

      const dlBtn = document.createElement("button");
      dlBtn.className = "btn btn-sm btn-primary";
      dlBtn.type = "button";
      dlBtn.textContent = "⬇️ Tải ảnh";

      const openBtn = document.createElement("button");
      openBtn.className = "btn btn-sm btn-secondary";
      openBtn.type = "button";
      openBtn.textContent = "🔍 QR";

      const markCardExpired = () => {
        card.classList.add("expired");
        thumb.classList.add("is-expired");
        thumb.replaceChildren(buildAlbumExpiredPlaceholder(statusLabel));
        dlBtn.disabled = true;
        dlBtn.title = statusLabel;
        openBtn.disabled = true;
        openBtn.title = statusLabel;
      };

      if (isExpired) {
        markCardExpired();
      } else {
        const img = document.createElement("img");
        img.crossOrigin = "anonymous";
        img.src = safeUrl(item.image_url);
        img.alt = item.frame_name || "Ảnh ghép Photobooth";
        img.loading = "lazy";
        img.onerror = () => markCardExpired();
        thumb.appendChild(img);
        thumb.addEventListener("click", (e) => {
          e.preventDefault();
          if (openBtn.disabled) return;
          albumModal.classList.add("hidden");
          showExportModalWithData(item, `📁 ${item.frame_name || "Ảnh kỷ niệm"}`);
        });
      }

      const headerRow = document.createElement("div");
      headerRow.className = "album-title-row";
      const title = document.createElement("div");
      title.style.fontWeight = "800";
      title.style.fontSize = "13.5px";
      title.style.whiteSpace = "nowrap";
      title.style.overflow = "hidden";
      title.style.textOverflow = "ellipsis";
      title.textContent = item.frame_name || "Ảnh Photobooth";
      headerRow.appendChild(title);

      if (sessionCode) {
        const codeBadge = document.createElement("span");
        codeBadge.className = "album-code-badge";
        codeBadge.textContent = sessionCode;
        headerRow.appendChild(codeBadge);
      }

      const meta = document.createElement("div");
      meta.className = "album-meta";
      meta.textContent = isExpired ? `${dt} • ${statusLabel}` : dt;

      const actions = document.createElement("div");
      actions.className = "album-actions";

      dlBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (dlBtn.disabled) return;
        downloadVerifiedFile(item.download_url, downloadFilename, dlBtn);
      });

      openBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (openBtn.disabled) return;
        albumModal.classList.add("hidden");
        showExportModalWithData(item, `📁 ${item.frame_name || "Ảnh kỷ niệm"}`);
      });

      const delBtn = document.createElement("button");
      delBtn.className = "btn btn-sm btn-danger";
      delBtn.type = "button";
      delBtn.textContent = "🗑️ Xóa";
      delBtn.addEventListener("click", async (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!confirm("Ẩn bộ ảnh này khỏi Album của bạn? (Các đơn in đang chờ vẫn được giữ an toàn)")) return;
        delBtn.disabled = true;
        try {
          const res = await fetchWithTimeout(
            `/api/album/${encodeURIComponent(item.export_id)}`,
            { method: "DELETE" },
            15000
          );
          if (handleAuthFailure(res.status)) return;
          const resData = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(resData.detail || "Xóa thất bại");
          showToast(
            resData.has_pending_print
              ? "🗑️ Đã ẩn khỏi Album (đơn in đang chờ vẫn được bảo toàn)!"
              : "🗑️ Đã xóa khỏi Album!"
          );
          await fetchAlbum();
        } catch (err) {
          showToast("❌ " + ((err && err.message) || "Xóa thất bại"));
          delBtn.disabled = false;
        }
      });

      actions.append(dlBtn, openBtn, delBtn);
      card.append(thumb, headerRow, meta, actions);
      albumGrid.appendChild(card);
    });
  }

  btnOpenAlbum.addEventListener("click", async () => {
    await fetchAlbum();
    albumModal.classList.remove("hidden");
  });
  btnCloseAlbumModal.addEventListener("click", () => albumModal.classList.add("hidden"));
  albumModal.addEventListener("click", (e) => {
    if (e.target === albumModal) albumModal.classList.add("hidden");
  });

  // ---------- SSE Live Updates ----------
  function connectSSE() {
    const es = new EventSource("/api/events");
    es.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "sessions_updated") {
          if (!isCapturing && !state.capturing) fetchSessions(false);
        }
        else if (msg.type === "frames_updated") {
          imageCache.clear();
          fetchFrames();
        } else if (msg.type === "packages_updated" || msg.type === "print_packages_updated") {
          Promise.all([fetchPackages(), fetchPrintPackages()]).then(() => {
            if (buyMorePrintModal && !buyMorePrintModal.classList.contains("hidden")) {
              renderBuyMorePrintOptions();
            }
          });
        } else if (msg.type === "settings_updated" || msg.type === "order_paid") {
          fetchModes();
          fetchFrames();
          fetchPackages();
          fetchPrintPackages().then(() => {
            if (buyMorePrintModal && !buyMorePrintModal.classList.contains("hidden")) {
              renderBuyMorePrintOptions();
            }
          });
          if (state.pendingOrder && state.pendingOrder.booth_token) {
            const matchedPkg = state.packages.find((p) => p.id === state.pendingOrder.package_id);
            if (matchedPkg) checkPendingSessionPayment(matchedPkg);
          }
          if (state.pendingOrder && state.pendingOrder.frame_id) {
            checkPendingFrameOrderStatus();
          }
          if (state.buyMoreJobId) checkBuyMorePrintStatus();
        } else if (msg.type === "booth_sessions_updated") {
          if (state.pendingOrder && state.pendingOrder.booth_token) {
            const matchedPkg = state.packages.find((p) => p.id === state.pendingOrder.package_id);
            if (matchedPkg) checkPendingSessionPayment(matchedPkg);
          }
        } else if (msg.type === "print_queue_updated") {
          if (state.buyMoreJobId) checkBuyMorePrintStatus();
        }
      } catch (_) {}
    };
  }

  // Boot
  checkAuthAndBoot();
})();
