(() => {
  const {
    MAX_EXPERIENCE,
    MAX_XP_LEVEL,
    HERO_TABS,
    TAB_ORDER,
    TOWN_BLDG_GROUPS,
    TOWN_CHAINS,
    BODY_SLOT_GROUPS,
    RESOURCE_COLORS,
    SCHOOL_CSS_VAR,
    SPELL_SCHOOL_LABELS,
    NON_TRANSFERABLE_ARTIFACT_IDS,
    WAR_MACHINE_ARTIFACT_IDS,
    COMBO_ARTIFACT_IDS,
    ICONS,
    ATLAS_SPECS,
    xpForLevel,
    levelForXp,
  } = window.HotAConstants;

  const probedAtlases = new Set();
  const failedAtlases = new Set();

  function probeAtlasOnce(category) {
    if (probedAtlases.has(category) || typeof Image === "undefined") return;
    probedAtlases.add(category);
    const img = new Image();
    img.onerror = () => {
      if (failedAtlases.has(category)) return;
      failedAtlases.add(category);
      document.documentElement.classList.add(`atlas-failed-${category}`);
      if (category === "resources") {
        for (let i = 0; i < state.resourceCardEls.length; i++) {
          const iconEl = state.resourceCardEls[i]?.querySelector(".resource-icon");
          if (iconEl) {
            const swatch = document.createElement("span");
            swatch.className = "resource-swatch";
            swatch.style.backgroundColor = RESOURCE_COLORS[i] || "#8e98ad";
            iconEl.replaceWith(swatch);
          }
        }
      }
    };
    const ver = category === "heroes" ? "?v=5" : category === "artifacts" ? "?v=6" : "";
    img.src = `/assets/${category}.webp${ver}`;
  }

  function resolveSpritePosition(category, id, sub = null) {
    const spec = ATLAS_SPECS[category];
    if (!spec || failedAtlases.has(category) || !Number.isInteger(id) || id < 0) return null;
    let idx = id;
    if (category === "skills") {
      if (id > 27) return null;
      const lvl = Math.max(1, Math.min(3, Math.trunc(sub || 1)));
      idx = id * 3 + (lvl - 1);
    }
    if (idx < 0 || idx > spec.max) return null;
    probeAtlasOnce(category);
    const col = idx % spec.cols;
    const row = Math.floor(idx / spec.cols);
    const xPct = spec.cols > 1 ? (col / (spec.cols - 1)) * 100 : 0;
    const yPct = spec.rows > 1 ? (row / (spec.rows - 1)) * 100 : 0;
    return `${xPct.toFixed(4)}% ${yPct.toFixed(4)}%`;
  }

  function createGameIcon(category, id, className, sub = null) {
    const pos = resolveSpritePosition(category, id, sub);
    if (!pos) return null;
    const el = document.createElement("span");
    el.className = className ? `game-sprite sprite-${category} ${className}` : `game-sprite sprite-${category}`;
    el.style.backgroundPosition = pos;
    el.setAttribute("aria-hidden", "true");
    return el;
  }

  function applyGamePortrait(el, category, id) {
    if (!el) return;
    const pos = resolveSpritePosition(category, id);
    if (!pos) {
      el.hidden = true;
      return;
    }
    if (el.dataset.spritePos !== pos) {
      el.dataset.spritePos = pos;
      el.style.backgroundPosition = pos;
    }
    el.hidden = false;
  }

  const state = {
    connected: false,
    isRefreshing: false,
    lastSyncRev: null,
    hasDeferredInputSync: false,
    deferredSlotSync: false,
    deferredTownSync: false,
    isFocusSyncInFlight: false,
    pendingManualRefresh: false,
    pendingFocusSync: false,
    mutationEpoch: 0,
    inFlightMutations: 0,
    activePlayer: -1,
    activeTab: "army",
    ownerFilter: "all",
    heroes: [],
    heroesByIndex: new Map(),
    players: [],
    playersByOwner: new Map(),
    map: null,
    lastMapLayers: null,
    decodedLayers: [],
    terrainCache: [],
    lastHoveredCellKey: "",
    creatures: [],
    creaturesById: new Map(),
    secondarySkills: [],
    skillsById: new Map(),
    spells: [],
    spellsById: new Map(),
    advSpells: [],
    artifacts: [],
    artifactsById: new Map(),
    nonScrollArtifacts: [],
    artifactsBySlot: new Map(),
    resourceNames: [],
    catalogVersion: 0,
    selectedHeroIndex: null,
    selectedSlot: 0,
    selectedCreatureId: null,
    selectedBodySlot: 0,
    selectedResourceOwner: null,
    renderedResourcePlayersKey: "",
    resourceCardEls: [],
    resourceInputEls: [],
    lastSyncedResValues: null,
    resourceWriteChain: Promise.resolve(),
    heroWriteChains: new Map(),
    queuedResourceValues: new Map(),
    dirtySkills: new Set(),
    dirtyStats: new Set(),
    lastEditedExpOrLevel: null,
    lastTouchedExpOrLevel: null,
    dirtySlot: false,
    dirtyResources: new Set(),
    staleTabs: new Set(),
    newSkillLevel: 3,
    mapLayer: 0,
    grailPingUntil: 0,
    grailPingRaf: null,
    spellSchoolFilter: "all",
    spellLevelFilter: "0",
    spellAdvOnly: false,
    isSpellBatchPending: false,
    artTransferTargetIndex: null,
    artTransferMode: "auto",
    artTransferSelectSig: "",
    artTransferSelectStructureSig: "",
    isArtTransferPending: false,
    towns: [],
    townsByIndex: new Map(),
    townBuildings: {},
    townBuildingsMeta: new Map(),
    townOwnerFilter: "active",
    townSubTab: "buildings",
    selectedTownIndex: null,
    townSelectedSlot: 0,
    townSelectedCreatureId: null,
    dirtyTownSlot: false,
    townWriteChain: Promise.resolve(),
    confirmStates: new Map(),
    lastApiTouchAt: 0,
    heroPicker: { listKey: "", btnById: new Map(), selectedBtn: null, matchedIds: [] },
    townPicker: { listKey: "", btnById: new Map(), selectedBtn: null, matchedIds: [] },
  };

  const els = {
    themeToggleBtn: document.getElementById("theme-toggle-btn"),
    connPill: document.getElementById("conn-pill"),
    connText: document.getElementById("conn-text"),
    refreshBtn: document.getElementById("refresh-btn"),
    refreshBtnLabel: document.getElementById("refresh-btn-label"),
    emptyRefreshBtn: document.getElementById("empty-refresh-btn"),
    heroSearch: document.getElementById("hero-search"),
    heroesCount: document.getElementById("heroes-count"),
    heroOwnerFilter: document.getElementById("hero-owner-filter"),
    heroList: document.getElementById("hero-list"),
    emptyState: document.getElementById("empty-state"),
    emptyTitle: document.getElementById("empty-title"),
    emptySubtitle: document.getElementById("empty-subtitle"),
    heroContent: document.getElementById("hero-content"),
    heroName: document.getElementById("hero-name"),
    heroHeaderPortrait: document.getElementById("hero-header-portrait"),
    heroOwnerDot: document.getElementById("hero-owner-dot"),
    heroMetaText: document.getElementById("hero-meta-text"),
    revertBtn: document.getElementById("revert-btn"),
    tabBadgeSkills: document.getElementById("tab-badge-skills"),
    tabBadgeSpells: document.getElementById("tab-badge-spells"),
    tabBadgeArtifacts: document.getElementById("tab-badge-artifacts"),
    statsDirtyPill: document.getElementById("stats-dirty-pill"),
    discardStatsBtn: document.getElementById("discard-stats-btn"),
    applyHeroAllBtn: document.getElementById("apply-hero-all-btn"),
    statExp: document.getElementById("stat-experience"),
    statLevel: document.getElementById("stat-level"),
    statMana: document.getElementById("stat-mana"),
    statMovement: document.getElementById("stat-movement"),
    statMorale: document.getElementById("stat-morale"),
    statLuck: document.getElementById("stat-luck"),
    fullManaBtn: document.getElementById("full-mana-btn"),
    fullMovBtn: document.getElementById("full-mov-btn"),
    maxMoraleBtn: document.getElementById("max-morale-btn"),
    maxLuckBtn: document.getElementById("max-luck-btn"),
    slotsList: document.getElementById("slots-list"),
    heroArmyCount: document.getElementById("hero-army-count"),
    slotEditor: document.getElementById("slot-editor"),
    slotEditorTitle: document.getElementById("slot-editor-title"),
    slotSelectedCreature: document.getElementById("slot-selected-creature"),
    creatureSearch: document.getElementById("creature-search"),
    creaturePickerList: document.getElementById("creature-picker-list"),
    slotCount: document.getElementById("slot-count"),
    applySlotBtn: document.getElementById("apply-slot-btn"),
    clearSlotBtn: document.getElementById("clear-slot-btn"),
    secSkillsCount: document.getElementById("sec-skills-count"),
    secSkillsList: document.getElementById("sec-skills-list"),
    secSkillLimitHint: document.getElementById("sec-skill-limit-hint"),
    secSkillSearch: document.getElementById("sec-skill-search"),
    secSkillCatalog: document.getElementById("sec-skill-catalog"),
    spellbookBadge: document.getElementById("spellbook-badge"),
    spellbookBadgeText: document.getElementById("spellbook-badge-text"),
    spellsLearnedCount: document.getElementById("spells-learned-count"),
    toggleSpellbookBtn: document.getElementById("toggle-spellbook-btn"),
    learnAllSpellsBtn: document.getElementById("learn-all-spells-btn"),
    learnAdvSpellsBtn: document.getElementById("learn-adv-spells-btn"),
    clearSpellsBtn: document.getElementById("clear-spells-btn"),
    spellSearch: document.getElementById("spell-search"),
    spellAdvOnlyBtn: document.getElementById("spell-adv-only-btn"),
    spellResetFiltersBtn: document.getElementById("spell-reset-filters-btn"),
    spellBatchBar: document.getElementById("spell-batch-bar"),
    spellBatchSummary: document.getElementById("spell-batch-summary"),
    learnLvl13SpellsBtn: document.getElementById("learn-lvl13-spells-btn"),
    learnLvl14SpellsBtn: document.getElementById("learn-lvl14-spells-btn"),
    learnFilteredSpellsBtn: document.getElementById("learn-filtered-spells-btn"),
    forgetFilteredSpellsBtn: document.getElementById("forget-filtered-spells-btn"),
    spellsGrid: document.getElementById("spells-grid"),
    artTransferTarget: document.getElementById("art-transfer-target"),
    artTransferBpTag: document.getElementById("art-transfer-bp-tag"),
    artTransferJumpBtn: document.getElementById("art-transfer-jump-btn"),
    artTransferModeBtns: Array.from(document.querySelectorAll("#art-transfer-mode .seg-btn")),
    equippedArtCount: document.getElementById("equipped-art-count"),
    bodySlotsGrid: document.getElementById("body-slots-grid"),
    artSlotTitle: document.getElementById("art-slot-title"),
    artSlotCurrent: document.getElementById("art-slot-current"),
    artSlotLockMsg: document.getElementById("art-slot-lock-msg"),
    artEquipSearch: document.getElementById("art-equip-search"),
    artEquipList: document.getElementById("art-equip-list"),
    transferArtBtn: document.getElementById("transfer-art-btn"),
    unequipArtBtn: document.getElementById("unequip-art-btn"),
    transferDupsBpBtn: document.getElementById("transfer-dups-bp-btn"),
    transferAllBpBtn: document.getElementById("transfer-all-bp-btn"),
    backpackCount: document.getElementById("backpack-count"),
    artBpSearch: document.getElementById("art-bp-search"),
    artBpList: document.getElementById("art-bp-list"),
    backpackList: document.getElementById("backpack-list"),
    playerTabs: document.getElementById("player-tabs"),
    resourcesGrid: document.getElementById("resources-grid"),
    resDirtyPill: document.getElementById("res-dirty-pill"),
    discardResBtn: document.getElementById("discard-res-btn"),
    applyResBtn: document.getElementById("apply-res-btn"),
    revertResBtn: document.getElementById("revert-res-btn"),
    grailHintBox: document.getElementById("grail-hint-box"),
    grailCoordsTitle: document.getElementById("grail-coords-title"),
    grailHeroHint: document.getElementById("grail-hero-hint"),
    grailChips: document.getElementById("grail-chips"),
    grailFocusBtn: document.getElementById("grail-focus-btn"),
    mapLayer0Btn: document.getElementById("map-layer-0"),
    mapLayer1Btn: document.getElementById("map-layer-1"),
    mapShowTowns: document.getElementById("map-show-towns"),
    mapShowHeroes: document.getElementById("map-show-heroes"),
    mapShowGrid: document.getElementById("map-show-grid"),
    grailCanvas: document.getElementById("grail-map-canvas"),
    grailHoverInfo: document.getElementById("grail-hover-info"),
    statusBar: document.querySelector(".statusbar"),
    statusBadge: document.getElementById("status-badge"),
    statusText: document.getElementById("status-text"),
    tabBadgeTowns: document.getElementById("tab-badge-towns"),
    townOwnerFilter: document.getElementById("town-owner-filter"),
    townFilterActiveBtn: document.getElementById("town-filter-active-btn"),
    townFilterAllBtn: document.getElementById("town-filter-all-btn"),
    townPickerCount: document.getElementById("town-picker-count"),
    revertTownBtn: document.getElementById("revert-town-btn"),
    townSelectorList: document.getElementById("town-selector-list"),
    townEmptyHint: document.getElementById("town-empty-hint"),
    townEditorBody: document.getElementById("town-editor-body"),
    townOwnerStripe: document.getElementById("town-owner-stripe"),
    townName: document.getElementById("town-name"),
    townHeaderPortrait: document.getElementById("town-header-portrait"),
    townTypeBadge: document.getElementById("town-type-badge"),
    townMetaText: document.getElementById("town-meta-text"),
    townResetDailyBtn: document.getElementById("town-reset-daily-btn"),
    townManaVortexBtn: document.getElementById("town-mana-vortex-btn"),
    townSubTabs: document.getElementById("town-subtabs"),
    townSubBadgeBuildings: document.getElementById("town-subbadge-buildings"),
    townSubBadgeArmy: document.getElementById("town-subbadge-army"),
    townSubBadgeHeroes: document.getElementById("town-subbadge-heroes"),
    townBuiltCount: document.getElementById("town-built-count"),
    townProgressFill: document.getElementById("town-progress-fill"),
    townBuildAllBtn: document.getElementById("town-build-all-btn"),
    townBuildAllGrailBtn: document.getElementById("town-build-all-grail-btn"),
    townChainsGrid: document.getElementById("town-chains-grid"),
    townDwellingsGrid: document.getElementById("town-dwellings-grid"),
    townBuildingsGroups: document.getElementById("town-buildings-groups"),
    townArmyCount: document.getElementById("town-army-count"),
    townArmyLayout: document.getElementById("town-army-layout"),
    townClearArmyBtn: document.getElementById("town-clear-army-btn"),
    townGarrisonHeroNote: document.getElementById("town-garrison-hero-note"),
    townGarrisonHeroNoteText: document.getElementById("town-garrison-hero-note-text"),
    townGotoGarrisonHeroBtn: document.getElementById("town-goto-garrison-hero-btn"),
    townSlotsList: document.getElementById("town-slots-list"),
    townSlotEditor: document.getElementById("town-slot-editor"),
    townSlotEditorTitle: document.getElementById("town-slot-editor-title"),
    townSlotSelectedCreature: document.getElementById("town-slot-selected-creature"),
    townCreatureSearch: document.getElementById("town-creature-search"),
    townCreaturePickerList: document.getElementById("town-creature-picker-list"),
    townSlotCount: document.getElementById("town-slot-count"),
    townApplySlotBtn: document.getElementById("town-apply-slot-btn"),
    townClearSlotBtn: document.getElementById("town-clear-slot-btn"),
    townRecruitsGrid: document.getElementById("town-recruits-grid"),
    townSwapHeroesBtn: document.getElementById("town-swap-heroes-btn"),
    townGarrisonHeroSlot: document.getElementById("town-garrison-hero-slot"),
    townVisitingHeroSlot: document.getElementById("town-visiting-hero-slot"),
    townMoveSlotHint: document.getElementById("town-move-slot-hint"),
    townHeroSearchWrap: document.getElementById("town-hero-search-wrap"),
    townHeroSearch: document.getElementById("town-hero-search"),
    townMovableHeroesList: document.getElementById("town-movable-heroes-list"),
    townSubPanelBuildings: document.getElementById("town-subpanel-buildings"),
    townSubPanelArmy: document.getElementById("town-subpanel-army"),
    townSubPanelHeroes: document.getElementById("town-subpanel-heroes"),
    tabBtns: Array.from(document.querySelectorAll(".tab-btn")),
    tabPanels: new Map(TAB_ORDER.map((id) => [id, document.getElementById(`panel-${id}`)])),
    heroOwnerFilterBtns: Array.from(document.querySelectorAll("#hero-owner-filter .seg-btn")),
    secSkillLevelBtns: Array.from(document.querySelectorAll("#sec-skill-level-group .seg-btn")),
    spellSchoolBtns: Array.from(document.querySelectorAll("#spell-school-filters .seg-btn")),
    spellLevelBtns: Array.from(document.querySelectorAll("#spell-level-filters .seg-btn")),
    townOwnerFilterBtns: Array.from(document.querySelectorAll("#town-owner-filter .seg-btn")),
    townSubTabBtns: Array.from(document.querySelectorAll("#town-subtabs .seg-btn")),
    townRecBulkBtns: Array.from(document.querySelectorAll(".town-rec-bulk")),
  };

  const skillInputs = {
    attack: document.getElementById("skill-attack"),
    defense: document.getElementById("skill-defense"),
    spell_power: document.getElementById("skill-spell_power"),
    knowledge: document.getElementById("skill-knowledge"),
  };

  const statTileMap = {
    attack: document.querySelector('[data-dirty-target="skill-attack"]'),
    defense: document.querySelector('[data-dirty-target="skill-defense"]'),
    spell_power: document.querySelector('[data-dirty-target="skill-spell_power"]'),
    knowledge: document.querySelector('[data-dirty-target="skill-knowledge"]'),
    expLvl: document.querySelector('[data-dirty-target="stat-exp-lvl"]'),
    spell_points: document.querySelector('[data-dirty-target="stat-mana"]'),
    movement: document.querySelector('[data-dirty-target="stat-movement"]'),
    morale_bonus: document.querySelector('[data-dirty-target="stat-morale"]'),
    luck_bonus: document.querySelector('[data-dirty-target="stat-luck"]'),
  };

  function setStatus(message, level = "info") {
    els.statusBar.classList.remove("is-ok", "is-warn", "is-err");
    let icon = ICONS.info;
    if (level === "ok") {
      els.statusBar.classList.add("is-ok");
      icon = ICONS.ok;
    } else if (level === "warn") {
      els.statusBar.classList.add("is-warn");
      icon = ICONS.warn;
    } else if (level === "err") {
      els.statusBar.classList.add("is-err");
      icon = ICONS.err;
    }
    els.statusBadge.innerHTML = icon;
    els.statusText.textContent = message;
  }

  function disarmConfirmation(key) {
    const entry = state.confirmStates.get(key);
    if (!entry) return;
    if (entry.timer) clearTimeout(entry.timer);
    if (entry.btn) {
      entry.btn.classList.remove("is-confirming");
      if (entry.labelEl) {
        entry.labelEl.textContent = entry.defaultText;
      } else {
        entry.btn.textContent = entry.defaultText;
      }
    }
    state.confirmStates.delete(key);
  }

  function disarmAllConfirmations() {
    for (const key of Array.from(state.confirmStates.keys())) {
      disarmConfirmation(key);
    }
  }

  function confirmWithArming(key, btn, confirmText, token = null) {
    if (!btn) return true;
    if (state.confirmStates.has(key)) {
      const existing = state.confirmStates.get(key);
      if (token !== null && existing.token !== null && existing.token !== token) {
        disarmConfirmation(key);
      } else {
        disarmConfirmation(key);
        return true;
      }
    }
    const labelEl = btn.querySelector("span") || null;
    const defaultText = labelEl ? labelEl.textContent : btn.textContent;
    btn.classList.add("is-confirming");
    if (labelEl) {
      labelEl.textContent = confirmText;
    } else {
      btn.textContent = confirmText;
    }
    const timer = setTimeout(() => disarmConfirmation(key), 4000);
    state.confirmStates.set(key, { btn, labelEl, defaultText, timer, token });
    return false;
  }

  function computeHeroMaxMana(hero) {
    if (!hero) return 10;
    const base = Math.max(10, (hero.knowledge || 0) * 10);
    const intel = (hero.sec_skills || []).find((s) => s.id === 24);
    const mult =
      intel?.level === 3 ? 2 : intel?.level === 2 ? 1.5 : intel?.level === 1 ? 1.25 : 1;
    return Math.max(hero.spell_points || 0, Math.floor(base * mult));
  }

  function setConnectionState(connected, text, level) {
    state.connected = connected;
    els.connPill.classList.remove("is-ok", "is-err");
    if (connected) {
      els.connPill.classList.add("is-ok");
    } else if (level === "err") {
      els.connPill.classList.add("is-err");
    }
    els.connText.textContent = text;
  }

  function reportClientLog(level, event, details = null) {
    try {
      fetch("/api/client_log", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ level, event, details }),
        keepalive: true,
      }).catch(() => {});
    } catch (_) {}
  }

  window.addEventListener("error", (e) => {
    reportClientLog("ERROR", "window.error", {
      message: e.message || String(e.error || "Unknown error"),
      source: e.filename || "",
      line: e.lineno || 0,
      col: e.colno || 0,
      stack: e.error?.stack ? String(e.error.stack).slice(0, 400) : "",
    });
  });

  window.addEventListener("unhandledrejection", (e) => {
    const reason = e.reason;
    reportClientLog("ERROR", "unhandledrejection", {
      message: reason?.message || String(reason || "Unknown rejection"),
      stack: reason?.stack ? String(reason.stack).slice(0, 400) : "",
    });
  });

  async function api(path, options = {}) {
    state.lastApiTouchAt = Date.now();
    const resp = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      const errMsg = data.error || data.message || `HTTP ${resp.status}`;
      if (path !== "/api/client_log") {
        reportClientLog("ERROR", `api_fail ${path}`, { status: resp.status, error: errMsg });
      }
      throw new Error(errMsg);
    }
    return data;
  }

  function indexCatalogs() {
    const creaturesById = new Map();
    for (let i = 0; i < state.creatures.length; i++) {
      const c = state.creatures[i];
      c._searchText = `${c.name || ""} ${c.plural || ""} ${c.town_name || ""}`.toLowerCase();
      creaturesById.set(c.id, c);
    }
    state.creaturesById = creaturesById;

    const skillsById = new Map();
    for (let i = 0; i < state.secondarySkills.length; i++) {
      const s = state.secondarySkills[i];
      s._searchText = String(s.name || "").toLowerCase();
      skillsById.set(s.id, s);
    }
    state.skillsById = skillsById;

    const spellsById = new Map();
    const advSpells = [];
    for (let i = 0; i < state.spells.length; i++) {
      const sp = state.spells[i];
      sp._searchText = String(sp.name || "").toLowerCase();
      spellsById.set(sp.id, sp);
      if (sp.is_adventure) advSpells.push(sp);
    }
    state.spellsById = spellsById;
    state.advSpells = advSpells;

    const artifactsById = new Map();
    const nonScrollArtifacts = [];
    const artifactsBySlot = new Map();
    for (let i = 0; i < state.artifacts.length; i++) {
      const a = state.artifacts[i];
      a._nameLower = String(a.name || "").toLowerCase();
      a._searchText = `${a.name || ""} ${a.slot_label || ""}`.toLowerCase();
      artifactsById.set(a.id, a);
      if (!a.is_scroll) {
        nonScrollArtifacts.push(a);
        if (Array.isArray(a.allowed_slots)) {
          for (let j = 0; j < a.allowed_slots.length; j++) {
            const sl = a.allowed_slots[j];
            let arr = artifactsBySlot.get(sl);
            if (!arr) {
              arr = [];
              artifactsBySlot.set(sl, arr);
            }
            arr.push(a);
          }
        }
      }
    }
    state.artifactsById = artifactsById;
    state.nonScrollArtifacts = nonScrollArtifacts;
    state.artifactsBySlot = artifactsBySlot;

    const townBuildingsMeta = new Map();
    for (const [typeKey, list] of Object.entries(state.townBuildings || {})) {
      const byId = new Map();
      for (let i = 0; i < list.length; i++) {
        byId.set(list[i].id, list[i]);
      }
      const groups = [];
      for (let g = 0; g < TOWN_BLDG_GROUPS.length; g++) {
        const grp = TOWN_BLDG_GROUPS[g];
        const items = list.filter((b) => b.category === grp.key);
        if (items.length > 0) {
          groups.push({ key: grp.key, title: grp.title, items });
        }
      }
      townBuildingsMeta.set(typeKey, { list, byId, groups });
    }
    state.townBuildingsMeta = townBuildingsMeta;
    state.catalogVersion++;
  }

  function setHeroes(heroes) {
    state.heroes = heroes;
    const map = new Map();
    for (let i = 0; i < heroes.length; i++) {
      const h = heroes[i];
      h._searchText = `${h.name || ""} ${h.owner_name || ""}`.toLowerCase();
      h._nameLower = String(h.name || "").toLowerCase();
      map.set(h.index, h);
    }
    state.heroesByIndex = map;
  }

  function setPlayers(players) {
    state.players = players;
    const map = new Map();
    for (let i = 0; i < players.length; i++) {
      map.set(players[i].owner, players[i]);
    }
    state.playersByOwner = map;
  }

  function upsertPlayer(player) {
    if (!player) return;
    const idx = state.players.findIndex((p) => p.owner === player.owner);
    if (idx >= 0) {
      state.players[idx] = player;
      state.playersByOwner.set(player.owner, player);
    }
  }

  function setTowns(towns) {
    state.towns = towns;
    const map = new Map();
    for (let i = 0; i < towns.length; i++) {
      map.set(towns[i].index, towns[i]);
    }
    state.townsByIndex = map;
  }

  function upsertTown(town) {
    if (!town) return;
    const idx = state.towns.findIndex((t) => t.index === town.index);
    if (idx >= 0) {
      state.towns[idx] = town;
      state.townsByIndex.set(town.index, town);
    }
  }

  function numArrayEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      if (a[i] !== b[i]) return false;
    }
    return true;
  }

  function armySlotEqual(a, b) {
    if (a === b) return true;
    if (!a || !b) return false;
    return a.id === b.id && a.count === b.count && a.name === b.name;
  }

  function armyEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      if (!armySlotEqual(a[i], b[i])) return false;
    }
    return true;
  }

  function secSkillsEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      const x = a[i];
      const y = b[i];
      if (x.id !== y.id || x.level !== y.level || x.display_slot !== y.display_slot || x.name !== y.name) {
        return false;
      }
    }
    return true;
  }

  function bodyArtifactsEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      const x = a[i];
      const y = b[i];
      if (
        x.slot !== y.slot ||
        x.id !== y.id ||
        x.subtype !== y.subtype ||
        x.locked !== y.locked ||
        x.name !== y.name ||
        x.slot_name !== y.slot_name
      ) {
        return false;
      }
    }
    return true;
  }

  function backpackEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      const x = a[i];
      const y = b[i];
      if (x.bp_index !== y.bp_index || x.id !== y.id || x.subtype !== y.subtype || x.name !== y.name) {
        return false;
      }
    }
    return true;
  }

  function townHeroRefEqual(a, b) {
    if (a === b) return true;
    if (!a || !b) return false;
    return (
      a.id === b.id &&
      a.index === b.index &&
      a.name === b.name &&
      a.level === b.level &&
      a.army_count === b.army_count
    );
  }

  function townRecruitsEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      const x = a[i];
      const y = b[i];
      if (
        x.tier !== y.tier ||
        x.count !== y.count ||
        x.built !== y.built ||
        x.upgraded !== y.upgraded ||
        x.label !== y.label
      ) {
        return false;
      }
    }
    return true;
  }

  function townsEqual(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) {
      const x = a[i];
      const y = b[i];
      if (
        x.index !== y.index ||
        x.owner !== y.owner ||
        x.owner_name !== y.owner_name ||
        x.owner_color !== y.owner_color ||
        x.is_active_player !== y.is_active_player ||
        x.name !== y.name ||
        x.type !== y.type ||
        x.type_name !== y.type_name ||
        x.x !== y.x ||
        x.y !== y.y ||
        x.z !== y.z ||
        x.mage_level !== y.mage_level ||
        x.built_this_turn !== y.built_this_turn ||
        x.mana_vortex_available !== y.mana_vortex_available ||
        !numArrayEqual(x.built_ids, y.built_ids) ||
        !numArrayEqual(x.buildable_ids, y.buildable_ids) ||
        !armyEqual(x.army, y.army) ||
        !townRecruitsEqual(x.recruits, y.recruits) ||
        !townHeroRefEqual(x.garrison_hero, y.garrison_hero) ||
        !townHeroRefEqual(x.visiting_hero, y.visiting_hero)
      ) {
        return false;
      }
    }
    return true;
  }

  function mapDynamicSig(mapData, heroes, selectedHeroIndex) {
    if (!mapData) return "";
    const g = mapData.grail;
    let sig = g
      ? `${g.has_grail ? 1 : 0},${g.x},${g.y},${g.z},${g.land_name || ""}`
      : "-";
    sig += `|${selectedHeroIndex ?? ""}|`;
    const towns = mapData.towns;
    if (Array.isArray(towns)) {
      for (let i = 0; i < towns.length; i++) {
        const t = towns[i];
        sig += `${t.x},${t.y},${t.z},${t.owner_color || ""},${t.owner_name || ""};`;
      }
    }
    sig += "|";
    for (let i = 0; i < heroes.length; i++) {
      const h = heroes[i];
      sig += `${h.index},${h.x},${h.y},${h.z},${h.owner};`;
    }
    return sig;
  }

  function currentHero() {
    return state.heroesByIndex.get(state.selectedHeroIndex) || null;
  }

  function sortHeroesList() {
    state.heroes.sort((a, b) => {
      const aActive = a.is_active_player ? 0 : 1;
      const bActive = b.is_active_player ? 0 : 1;
      if (aActive !== bActive) return aActive - bActive;
      const aOwner = a.owner ?? 99;
      const bOwner = b.owner ?? 99;
      if (aOwner !== bOwner) return aOwner - bOwner;
      const powerDiff = (b.power ?? 0) - (a.power ?? 0);
      if (powerDiff !== 0) return powerDiff;
      const lvlDiff = (b.level ?? 0) - (a.level ?? 0);
      if (lvlDiff !== 0) return lvlDiff;
      const expDiff = (b.experience ?? 0) - (a.experience ?? 0);
      if (expDiff !== 0) return expDiff;
      const nameDiff = String(a.name || "").localeCompare(String(b.name || ""), "ru");
      if (nameDiff !== 0) return nameDiff;
      return (a.index ?? 0) - (b.index ?? 0);
    });
  }

  function updateHeroInState(updated) {
    if (!updated) return;
    const prevKey = heroesListKey(state.heroes);
    const idx = state.heroes.findIndex((h) => h.index === updated.index);
    if (idx >= 0) {
      updated._searchText = `${updated.name || ""} ${updated.owner_name || ""}`.toLowerCase();
      updated._nameLower = String(updated.name || "").toLowerCase();
      state.heroes[idx] = updated;
      state.heroesByIndex.set(updated.index, updated);
      sortHeroesList();
      if (heroesListKey(state.heroes) !== prevKey) {
        renderHeroList();
      }
    }
  }

  function clampInt(raw, fallback, min, max) {
    const n = Number.parseInt(String(raw).trim(), 10);
    if (Number.isNaN(n)) return fallback;
    return Math.max(min, Math.min(max, n));
  }

  function updateSlotActionState() {
    const hero = currentHero();
    const slot = hero ? hero.army[state.selectedSlot] : null;
    if (!slot) {
      els.applySlotBtn.classList.remove("btn-primary");
      els.applySlotBtn.classList.add("btn-secondary");
      els.slotEditor?.classList.remove("is-dirty");
      return;
    }
    const isEmpty = slot.id < 0 || slot.count <= 0;
    const rawCount = els.slotCount.value.trim();
    const count = rawCount === "" ? 0 : clampInt(rawCount, 0, 0, 999999);
    const hasValidCreature = state.selectedCreatureId !== null && !Number.isNaN(state.selectedCreatureId);
    const differs = isEmpty
      ? hasValidCreature && count > 0
      : state.selectedCreatureId !== slot.id || count !== slot.count;
    const isDirtyVisual = state.dirtySlot && differs;
    const elevatePrimary = isEmpty ? hasValidCreature && count > 0 : differs;

    els.applySlotBtn.classList.toggle("btn-primary", elevatePrimary);
    els.applySlotBtn.classList.toggle("btn-secondary", !elevatePrimary);
    els.slotEditor?.classList.toggle("is-dirty", isDirtyVisual);
  }

  function updateDirtyIndicators() {
    const heroDirty = state.dirtySkills.size > 0 || state.dirtyStats.size > 0;
    els.statsDirtyPill.hidden = !heroDirty;
    els.discardStatsBtn.hidden = !heroDirty;
    els.applyHeroAllBtn.classList.toggle("btn-primary", heroDirty);
    els.applyHeroAllBtn.classList.toggle("btn-secondary", !heroDirty);

    statTileMap.attack?.classList.toggle("is-dirty", state.dirtySkills.has("attack"));
    statTileMap.defense?.classList.toggle("is-dirty", state.dirtySkills.has("defense"));
    statTileMap.spell_power?.classList.toggle("is-dirty", state.dirtySkills.has("spell_power"));
    statTileMap.knowledge?.classList.toggle("is-dirty", state.dirtySkills.has("knowledge"));
    statTileMap.expLvl?.classList.toggle(
      "is-dirty",
      state.dirtyStats.has("experience") || state.dirtyStats.has("level")
    );
    statTileMap.spell_points?.classList.toggle("is-dirty", state.dirtyStats.has("spell_points"));
    statTileMap.movement?.classList.toggle("is-dirty", state.dirtyStats.has("movement"));
    statTileMap.morale_bonus?.classList.toggle("is-dirty", state.dirtyStats.has("morale_bonus"));
    statTileMap.luck_bonus?.classList.toggle("is-dirty", state.dirtyStats.has("luck_bonus"));

    updateSlotActionState();

    const resDirty = state.dirtyResources.size > 0;
    els.resDirtyPill.hidden = !resDirty;
    els.discardResBtn.hidden = !resDirty;
    els.applyResBtn.classList.toggle("btn-primary", resDirty);
    els.applyResBtn.classList.toggle("btn-secondary", !resDirty);
    for (let i = 0; i < state.resourceCardEls.length; i++) {
      state.resourceCardEls[i].classList.toggle("is-dirty", state.dirtyResources.has(i));
    }
  }

  function clearHeroDirty() {
    state.dirtySkills.clear();
    state.dirtyStats.clear();
    state.lastEditedExpOrLevel = null;
    state.lastTouchedExpOrLevel = null;
    state.dirtySlot = false;
    state.deferredSlotSync = false;
    updateDirtyIndicators();
  }

  function clearAllDirty() {
    clearHeroDirty();
    state.dirtyResources.clear();
    updateDirtyIndicators();
  }

  function syncInputValue(input, newVal, prevVal, dirtySet, key, { fromFocus = false } = {}) {
    if (!input) return;
    const strVal = String(newVal);
    const serverChanged = prevVal !== undefined && prevVal !== null && prevVal !== newVal;
    const isDirty = dirtySet.has(key);
    const isActivelyFocused =
      typeof document.hasFocus === "function"
        ? document.hasFocus() && document.activeElement === input
        : document.activeElement === input;

    if (fromFocus) {
      if (!isDirty || serverChanged) {
        input.value = strVal;
        dirtySet.delete(key);
      }
    } else if (!isDirty) {
      if (!isActivelyFocused) {
        input.value = strVal;
      } else if (input.value !== strVal) {
        state.hasDeferredInputSync = true;
      }
    }
  }

  function heroesListKey(heroes) {
    return heroes
      .map((h) => `${h.index}:${h.id}:${h.owner}:${h.is_active_player ? 1 : 0}:${h.level}:${h.x},${h.y},${h.z}:${h.name}`)
      .join("|");
  }

  function formatHeroCoords(hero) {
    if (!Number.isInteger(hero.x) || !Number.isInteger(hero.y) || hero.x < 0 || hero.y < 0) {
      return "В гарнизоне";
    }
    const zTag = hero.z === 1 ? " · Подз." : "";
    return `${hero.x}, ${hero.y}${zTag}`;
  }

  function updateTabBadges(hero) {
    if (!hero) {
      els.tabBadgeSkills.textContent = "—";
      els.tabBadgeSpells.textContent = "—";
      els.tabBadgeArtifacts.textContent = "—";
      return;
    }
    els.tabBadgeSkills.textContent = `${hero.sec_skills.length}/8`;
    els.tabBadgeSpells.textContent = String(hero.learned_spells.length);
    const equippedCount = hero.body_artifacts.filter((s) => s.id >= 0 && !s.locked).length;
    els.tabBadgeArtifacts.textContent = String(equippedCount);
  }

  function updateHeroHeader(hero) {
    els.revertBtn.disabled = false;
    els.heroName.textContent = hero.name;
    els.heroOwnerDot.style.backgroundColor = hero.owner_color;
    applyGamePortrait(els.heroHeaderPortrait, "heroes", hero.id);
    els.heroMetaText.textContent = `${hero.owner_name} · Ур. ${hero.level} · ${formatHeroCoords(hero)}`;
    if (els.fullManaBtn) {
      const targetMana = computeHeroMaxMana(hero);
      els.fullManaBtn.title = `Мгновенно восстановить полную ману в игре до ${targetMana} (1 клик)`;
    }
    if (els.fullMovBtn) {
      const targetMov = Math.max(hero.movement || 0, hero.max_movement || 2000);
      els.fullMovBtn.title = `Мгновенно восстановить полный запас хода в игре до ${targetMov} (1 клик)`;
    }
    updateTabBadges(hero);
  }

  function cancelGrailPing() {
    if (state.grailPingRaf && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(state.grailPingRaf);
      state.grailPingRaf = null;
    }
    state.grailPingUntil = 0;
  }

  function flushTabIfStale(tabName, hero) {
    if (!hero || !state.staleTabs.has(tabName)) return;
    state.staleTabs.delete(tabName);
    if (tabName === "army") {
      if (!state.dirtySlot) {
        selectSlot(state.selectedSlot, false);
      } else {
        renderSlots(hero);
      }
    } else if (tabName === "skills") {
      renderSecondarySkills(hero);
    } else if (tabName === "spells") {
      renderSpells(hero);
    } else if (tabName === "artifacts") {
      renderArtifacts(hero);
    }
  }

  function switchTab(tabName, { triggerSync = true } = {}) {
    disarmAllConfirmations();
    if (tabName !== "grail") {
      cancelGrailPing();
    }
    state.activeTab = tabName;
    for (let i = 0; i < els.tabBtns.length; i++) {
      const btn = els.tabBtns[i];
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    }
    for (let i = 0; i < TAB_ORDER.length; i++) {
      const id = TAB_ORDER[i];
      const panel = els.tabPanels.get(id);
      if (panel) panel.hidden = id !== tabName;
    }
    if (tabName === "grail") {
      renderGrailMap();
    } else if (tabName === "town") {
      renderTownEditor();
    } else {
      flushTabIfStale(tabName, currentHero());
    }
    if (triggerSync && state.connected) {
      syncState({ fromFocus: false });
    }
  }

  function updateHeroListSelection() {
    const items = els.heroList.children;
    for (let i = 0; i < items.length; i++) {
      const el = items[i];
      if (!el.dataset || el.dataset.heroIndex === undefined) continue;
      const isSelected = Number(el.dataset.heroIndex) === state.selectedHeroIndex;
      el.classList.toggle("is-selected", isSelected);
      el.setAttribute("aria-selected", isSelected ? "true" : "false");
    }
  }

  function renderHeroList() {
    const owners = new Set();
    let hasActiveHeroes = false;
    for (let i = 0; i < state.heroes.length; i++) {
      const h = state.heroes[i];
      owners.add(h.owner);
      if (h.is_active_player) hasActiveHeroes = true;
    }
    const showOwnerFilter = owners.size > 1 && hasActiveHeroes;
    els.heroOwnerFilter.hidden = !showOwnerFilter;
    if (!showOwnerFilter && state.ownerFilter === "active") {
      state.ownerFilter = "all";
      for (let i = 0; i < els.heroOwnerFilterBtns.length; i++) {
        const b = els.heroOwnerFilterBtns[i];
        b.classList.toggle("is-active", b.dataset.ownerFilter === "all");
      }
    }

    const q = els.heroSearch.value.trim().toLowerCase();
    const isFiltered = Boolean(q) || state.ownerFilter === "active";
    const filtered = [];
    for (let i = 0; i < state.heroes.length; i++) {
      const h = state.heroes[i];
      if (state.ownerFilter === "active" && !h.is_active_player) continue;
      if (q && !(h._searchText || `${h.name} ${h.owner_name}`.toLowerCase()).includes(q)) continue;
      filtered.push(h);
    }

    els.heroesCount.textContent =
      isFiltered && state.heroes.length > 0
        ? `${filtered.length}/${state.heroes.length}`
        : String(filtered.length);
    els.heroList.textContent = "";

    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "sidebar-empty-hint";
      const msg = document.createElement("div");
      msg.textContent = state.connected
        ? state.heroes.length === 0
          ? "Активных героев нет"
          : "Герои не найдены"
        : "Нет подключения к игре";
      empty.appendChild(msg);
      if (state.connected && state.heroes.length > 0 && isFiltered) {
        const resetBtn = document.createElement("button");
        resetBtn.type = "button";
        resetBtn.className = "btn btn-ghost btn-sm picker-empty-action";
        resetBtn.textContent = "Сбросить фильтр";
        resetBtn.addEventListener("click", () => {
          els.heroSearch.value = "";
          state.ownerFilter = "all";
          for (let i = 0; i < els.heroOwnerFilterBtns.length; i++) {
            const b = els.heroOwnerFilterBtns[i];
            b.classList.toggle("is-active", b.dataset.ownerFilter === "all");
          }
          renderHeroList();
        });
        empty.appendChild(resetBtn);
      }
      els.heroList.appendChild(empty);
      return;
    }

    const frag = document.createDocumentFragment();
    for (let i = 0; i < filtered.length; i++) {
      const hero = filtered[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "hero-item";
      btn.dataset.heroIndex = String(hero.index);
      btn.style.setProperty("--owner-color", hero.owner_color || "#8e98ad");
      btn.setAttribute("role", "option");
      const isSelected = hero.index === state.selectedHeroIndex;
      btn.setAttribute("aria-selected", isSelected ? "true" : "false");
      if (isSelected) btn.classList.add("is-selected");

      const portrait = createGameIcon("heroes", hero.id, "hero-item-portrait");

      const main = document.createElement("span");
      main.className = "hero-item-main";

      const nameRow = document.createElement("span");
      nameRow.className = "hero-item-name-row";

      if (hero.is_active_player) {
        const starWrap = document.createElement("span");
        starWrap.className = "hero-star-wrap";
        starWrap.innerHTML = ICONS.star;
        starWrap.title = "Активный игрок";
        nameRow.appendChild(starWrap);
      }

      const name = document.createElement("span");
      name.className = "hero-item-name";
      name.textContent = hero.name;
      nameRow.appendChild(name);

      const sub = document.createElement("span");
      sub.className = "hero-item-sub";
      sub.textContent = `${hero.owner_name} · ${formatHeroCoords(hero)}`;

      main.append(nameRow, sub);

      const lvl = document.createElement("span");
      lvl.className = "hero-item-lvl";
      lvl.textContent = `Ур.${hero.level}`;

      if (portrait) {
        btn.append(portrait, main, lvl);
      } else {
        btn.append(main, lvl);
      }
      frag.appendChild(btn);
    }
    els.heroList.appendChild(frag);
  }

  /* ================================================================== */
  /* ARMY SLOTS & INLINE CREATURE PICKER                                */
  /* ================================================================== */
  function updateSelectedCreatureLabel() {
    const c = state.creaturesById.get(state.selectedCreatureId);
    els.slotSelectedCreature.textContent = c ? `${c.name} (${c.town_name})` : "Не выбрано";
  }

  function applyHeroPickerSelectionInPlace(scrollIntoView = true) {
    const picker = state.heroPicker;
    const prevBtn = picker.selectedBtn;
    const nextBtn = picker.btnById.get(state.selectedCreatureId) || null;
    if (prevBtn && prevBtn !== nextBtn) {
      prevBtn.classList.remove("is-selected");
      prevBtn.setAttribute("aria-selected", "false");
    }
    if (nextBtn) {
      nextBtn.classList.add("is-selected");
      nextBtn.setAttribute("aria-selected", "true");
      if (scrollIntoView && typeof nextBtn.scrollIntoView === "function") {
        nextBtn.scrollIntoView({ block: "nearest" });
      }
    }
    picker.selectedBtn = nextBtn;
  }

  function renderCreaturePicker({ allowWarMachineId = null, selectId = null } = {}) {
    const q = els.creatureSearch.value.trim().toLowerCase();
    const effectiveWarMachineId =
      allowWarMachineId !== null && state.creaturesById.get(allowWarMachineId)?.is_war_machine
        ? allowWarMachineId
        : null;
    const listKey = `${state.catalogVersion}|${q}|${effectiveWarMachineId ?? ""}`;
    const picker = state.heroPicker;

    if (picker.listKey === listKey && els.creaturePickerList.childElementCount > 0) {
      if (selectId !== null && picker.btnById.has(selectId)) {
        state.selectedCreatureId = selectId;
      } else if (state.selectedCreatureId !== null && picker.btnById.has(state.selectedCreatureId)) {
        // keep current selection
      } else if (picker.matchedIds.length > 0) {
        state.selectedCreatureId = picker.matchedIds[0];
      } else {
        state.selectedCreatureId = null;
      }
      updateSelectedCreatureLabel();
      applyHeroPickerSelectionInPlace(true);
      if (picker.matchedIds.length === 0) {
        updateSlotActionState();
      }
      return;
    }

    const matched = [];
    for (let i = 0; i < state.creatures.length; i++) {
      const c = state.creatures[i];
      if (c.is_war_machine && c.id !== effectiveWarMachineId) continue;
      if (q && !(c._searchText || `${c.name} ${c.plural} ${c.town_name}`.toLowerCase()).includes(q)) continue;
      matched.push(c);
    }

    const matchedIds = new Array(matched.length);
    const matchedIdSet = new Set();
    for (let i = 0; i < matched.length; i++) {
      const id = matched[i].id;
      matchedIds[i] = id;
      matchedIdSet.add(id);
    }

    if (selectId !== null && matchedIdSet.has(selectId)) {
      state.selectedCreatureId = selectId;
    } else if (state.selectedCreatureId !== null && matchedIdSet.has(state.selectedCreatureId)) {
      // keep current selection
    } else if (matched.length > 0) {
      state.selectedCreatureId = matched[0].id;
    } else {
      state.selectedCreatureId = null;
    }

    updateSelectedCreatureLabel();
    els.creaturePickerList.textContent = "";
    picker.listKey = listKey;
    picker.btnById = new Map();
    picker.selectedBtn = null;
    picker.matchedIds = matchedIds;

    if (matched.length === 0) {
      const empty = document.createElement("div");
      empty.className = "picker-empty";
      empty.textContent = "Существа не найдены";
      els.creaturePickerList.appendChild(empty);
      updateSlotActionState();
      return;
    }

    const frag = document.createDocumentFragment();
    let selectedBtn = null;
    for (let i = 0; i < matched.length; i++) {
      const c = matched[i];
      const opt = document.createElement("button");
      opt.type = "button";
      opt.className = "picker-option";
      opt.setAttribute("role", "option");
      const isSelected = c.id === state.selectedCreatureId;
      opt.setAttribute("aria-selected", isSelected ? "true" : "false");
      if (isSelected) {
        opt.classList.add("is-selected");
        selectedBtn = opt;
      }
      opt.dataset.creatureId = String(c.id);

      const crIcon = createGameIcon("creatures", c.id, "picker-option-icon");

      const name = document.createElement("span");
      name.className = "picker-option-name";
      name.textContent = c.name;

      const meta = document.createElement("span");
      meta.className = "picker-option-meta";
      meta.textContent = c.town_name;

      if (crIcon) {
        opt.append(crIcon, name, meta);
      } else {
        opt.append(name, meta);
      }
      picker.btnById.set(c.id, opt);
      frag.appendChild(opt);
    }

    els.creaturePickerList.appendChild(frag);
    picker.selectedBtn = selectedBtn;

    if (selectedBtn && typeof selectedBtn.scrollIntoView === "function") {
      selectedBtn.scrollIntoView({ block: "nearest" });
    }
  }

  function renderSlots(hero) {
    els.slotsList.textContent = "";
    let occupiedCount = 0;
    for (let i = 0; i < 7; i++) {
      const s = hero.army[i];
      if (s && s.id >= 0 && s.count > 0) occupiedCount++;
    }
    if (els.heroArmyCount) {
      els.heroArmyCount.textContent = `${occupiedCount}/7`;
    }

    const frag = document.createDocumentFragment();
    for (let i = 0; i < 7; i++) {
      const slot = hero.army[i];
      const isSelected = i === state.selectedSlot;
      const isEmpty = slot.id < 0 || slot.count <= 0;
      const isLastStack = !isEmpty && occupiedCount <= 1;

      const row = document.createElement("div");
      row.className = "slot-row";
      row.setAttribute("role", "option");
      row.setAttribute("tabindex", "0");
      row.setAttribute("aria-selected", isSelected ? "true" : "false");
      if (isSelected) row.classList.add("is-selected");
      if (isEmpty) row.classList.add("is-empty");

      const num = document.createElement("span");
      num.className = "slot-num";
      num.textContent = String(i + 1);

      const slotIcon = !isEmpty ? createGameIcon("creatures", slot.id, "slot-creature-icon") : null;

      const name = document.createElement("span");
      name.className = "slot-name";
      name.textContent = isEmpty ? "Пустой слот" : slot.name;
      if (!isEmpty) name.title = slot.name;

      const qty = document.createElement("span");
      qty.className = "slot-qty";
      qty.textContent = isEmpty ? "—" : slot.count.toLocaleString("ru-RU");

      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "slot-inline-clear";
      clearBtn.innerHTML = ICONS.close;
      clearBtn.setAttribute("aria-label", `Очистить слот ${i + 1}`);
      if (isEmpty) {
        clearBtn.style.visibility = "hidden";
        clearBtn.tabIndex = -1;
      } else if (isLastStack) {
        clearBtn.disabled = true;
        clearBtn.title = "Нельзя удалить последний стек в армии героя";
      } else {
        clearBtn.title = `Очистить слот ${i + 1}`;
      }
      clearBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!isEmpty && !isLastStack && !clearBtn.disabled) {
          clearBtn.disabled = true;
          clearSlot(i).then((ok) => {
            if (!ok && clearBtn.isConnected) clearBtn.disabled = false;
          });
        }
      });

      if (slotIcon) {
        row.append(num, slotIcon, name, qty, clearBtn);
      } else {
        row.append(num, name, qty, clearBtn);
      }
      row.addEventListener("click", () => selectSlot(i, true));
      row.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectSlot(i, true);
        }
      });

      frag.appendChild(row);
    }
    els.slotsList.appendChild(frag);

    const activeSlot = hero.army[state.selectedSlot];
    const activeEmpty = !activeSlot || activeSlot.id < 0 || activeSlot.count <= 0;
    const activeIsLast = !activeEmpty && occupiedCount <= 1;
    els.clearSlotBtn.disabled = activeEmpty || activeIsLast;
    els.clearSlotBtn.title = activeIsLast
      ? "Нельзя очистить последний стек в армии героя"
      : activeEmpty
        ? "Слот уже пуст"
        : "Очистить выбранный слот";
  }

  function selectSlot(slotIdx, fromClick = false) {
    state.selectedSlot = Math.max(0, Math.min(6, slotIdx));
    state.dirtySlot = false;
    state.deferredSlotSync = false;
    els.slotEditorTitle.textContent = `Слот ${state.selectedSlot + 1}`;

    const hero = currentHero();
    if (!hero) return;

    renderSlots(hero);
    const slot = hero.army[state.selectedSlot];

    if (slot.id >= 0 && slot.count > 0) {
      const q = els.creatureSearch.value.trim().toLowerCase();
      const slotCreature = state.creaturesById.get(slot.id);
      const matchesCurrentSearch =
        !q ||
        (slotCreature &&
          (slotCreature._searchText || `${slotCreature.name} ${slotCreature.plural} ${slotCreature.town_name}`.toLowerCase())
            .includes(q));
      if (!matchesCurrentSearch) {
        els.creatureSearch.value = "";
      }
      renderCreaturePicker({ allowWarMachineId: slot.id, selectId: slot.id });
      els.slotCount.value = String(slot.count);
      if (fromClick) {
        els.slotCount.focus();
        els.slotCount.select();
      }
    } else {
      renderCreaturePicker({ allowWarMachineId: null, selectId: null });
      els.slotCount.value = "30";
      if (fromClick) {
        els.creatureSearch.focus();
      }
    }
    updateSlotActionState();
  }

  /* ================================================================== */
  /* SECONDARY SKILLS (1-CLICK ADD)                                     */
  /* ================================================================== */
  function renderSecondarySkillCatalog(hero, learnedIds = null) {
    const learned = learnedIds || new Set(hero.sec_skills.map((s) => s.id));
    const atLimit = hero.sec_skills.length >= 8;
    const remaining = Math.max(0, 8 - hero.sec_skills.length);
    els.secSkillLimitHint.textContent = atLimit
      ? "Достигнут предел 8/8 — удалите навык выше, чтобы добавить новый"
      : `Нажмите на навык, чтобы сразу выдать (свободно слотов: ${remaining})`;

    const q = els.secSkillSearch.value.trim().toLowerCase();
    els.secSkillCatalog.textContent = "";

    const available = [];
    for (let i = 0; i < state.secondarySkills.length; i++) {
      const s = state.secondarySkills[i];
      if (learned.has(s.id)) continue;
      if (q && !(s._searchText || s.name.toLowerCase()).includes(q)) continue;
      available.push(s);
    }

    if (available.length === 0) {
      const empty = document.createElement("div");
      empty.className = "picker-empty";
      empty.style.gridColumn = "1 / -1";
      const txt = document.createElement("span");
      txt.textContent = q ? "Навыки по запросу не найдены" : "Все доступные навыки уже изучены";
      empty.appendChild(txt);
      if (q) {
        const resetBtn = document.createElement("button");
        resetBtn.type = "button";
        resetBtn.className = "btn btn-ghost btn-sm picker-empty-action";
        resetBtn.textContent = "Сбросить поиск";
        resetBtn.addEventListener("click", () => {
          els.secSkillSearch.value = "";
          renderSecondarySkillCatalog(hero);
          els.secSkillSearch.focus();
        });
        empty.appendChild(resetBtn);
      }
      els.secSkillCatalog.appendChild(empty);
      return;
    }

    const lvlLabel = state.newSkillLevel === 1 ? "Базовый" : state.newSkillLevel === 2 ? "Продвинутый" : "Экспертный";
    const frag = document.createDocumentFragment();
    for (let i = 0; i < available.length; i++) {
      const s = available[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "skill-add-tile";
      btn.disabled = atLimit;
      btn.title = atLimit ? "Достигнут предел 8 навыков" : `Выдать «${s.name}» (${lvlLabel})`;

      const skIcon = createGameIcon("skills", s.id, "skill-tile-icon", state.newSkillLevel);

      const name = document.createElement("span");
      name.className = "skill-add-name";
      name.textContent = s.name;

      const plus = document.createElement("span");
      plus.className = "skill-add-plus";
      plus.setAttribute("aria-hidden", "true");
      plus.textContent = "+";

      if (skIcon) {
        btn.append(skIcon, name, plus);
      } else {
        btn.append(name, plus);
      }
      btn.addEventListener("click", () => {
        if (!atLimit && !btn.disabled) {
          btn.disabled = true;
          updateSecondarySkill(s.id, state.newSkillLevel).then((ok) => {
            if (!ok && btn.isConnected) btn.disabled = false;
          });
        }
      });
      frag.appendChild(btn);
    }
    els.secSkillCatalog.appendChild(frag);
  }

  function renderSecondarySkills(hero) {
    const learnedIds = new Set(hero.sec_skills.map((s) => s.id));
    els.secSkillsCount.textContent = `${hero.sec_skills.length} / 8`;
    els.secSkillsList.textContent = "";

    if (hero.sec_skills.length === 0) {
      const p = document.createElement("p");
      p.className = "section-hint";
      p.textContent = "У героя пока нет вторичных навыков — нажмите на любой навык ниже, чтобы выдать.";
      els.secSkillsList.appendChild(p);
    } else {
      const parseValidSlot = (val) => {
        if (val === null || val === undefined || val === "" || typeof val === "boolean") {
          return null;
        }
        const n = Number(val);
        return Number.isInteger(n) && n >= 1 && n <= 8 ? n : null;
      };
      const reservedSlots = new Set();
      for (const sk of hero.sec_skills) {
        const slot = parseValidSlot(sk.display_slot);
        if (slot !== null) {
          reservedSlots.add(slot);
        }
      }
      const assignedSlots = new Set();
      const resolveSlotNum = (sk, idx) => {
        const rawSlot = parseValidSlot(sk.display_slot);
        if (rawSlot !== null && !assignedSlots.has(rawSlot)) {
          assignedSlots.add(rawSlot);
          return rawSlot;
        }
        const preferred = idx + 1;
        if (preferred >= 1 && preferred <= 8 && !reservedSlots.has(preferred) && !assignedSlots.has(preferred)) {
          reservedSlots.add(preferred);
          assignedSlots.add(preferred);
          return preferred;
        }
        for (let candidate = 1; candidate <= 8; candidate++) {
          if (!reservedSlots.has(candidate) && !assignedSlots.has(candidate)) {
            reservedSlots.add(candidate);
            assignedSlots.add(candidate);
            return candidate;
          }
        }
        return idx + 1;
      };

      const frag = document.createDocumentFragment();
      hero.sec_skills.forEach((sk, idx) => {
        const card = document.createElement("div");
        card.className = "sec-skill-card";

        const info = document.createElement("div");
        info.className = "sec-skill-info";

        const num = document.createElement("span");
        num.className = "slot-num";
        num.textContent = String(resolveSlotNum(sk, idx));

        const skIcon = createGameIcon("skills", sk.id, "sec-skill-icon", sk.level);

        const nm = document.createElement("span");
        nm.className = "sec-skill-name";
        nm.textContent = sk.name;
        nm.title = sk.name;

        if (skIcon) {
          info.append(num, skIcon, nm);
        } else {
          info.append(num, nm);
        }

        const ctrls = document.createElement("div");
        ctrls.className = "sec-skill-controls";

        const lvlGroup = document.createElement("div");
        lvlGroup.className = "lvl-segmented";
        for (const [lvl, label, fullLabel] of [
          [1, "Баз.", "Базовый"],
          [2, "Продв.", "Продвинутый"],
          [3, "Эксп.", "Экспертный"],
        ]) {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "lvl-pill";
          if (sk.level === lvl) b.classList.add("is-active");
          b.textContent = label;
          b.title = `${sk.name}: ${fullLabel}`;
          b.addEventListener("click", () => {
            if (sk.level !== lvl) updateSecondarySkill(sk.id, lvl);
          });
          lvlGroup.appendChild(b);
        }

        const del = document.createElement("button");
        del.type = "button";
        del.className = "icon-remove-btn";
        del.innerHTML = ICONS.close;
        del.title = `Удалить «${sk.name}»`;
        del.setAttribute("aria-label", `Удалить навык ${sk.name}`);
        del.addEventListener("click", () => {
          if (del.disabled) return;
          del.disabled = true;
          updateSecondarySkill(sk.id, 0).then((ok) => {
            if (!ok && del.isConnected) del.disabled = false;
          });
        });

        ctrls.append(lvlGroup, del);
        card.append(info, ctrls);
        frag.appendChild(card);
      });
      els.secSkillsList.appendChild(frag);
    }

    renderSecondarySkillCatalog(hero, learnedIds);
  }

  /* ================================================================== */
  /* SPELLBOOK                                                          */
  /* ================================================================== */
  function spellMatchesLevelFilter(sp, levelFilter) {
    if (!levelFilter || levelFilter === "0") return true;
    if (levelFilter === "1-3") return sp.level >= 1 && sp.level <= 3;
    const exact = Number.parseInt(levelFilter, 10);
    return Number.isNaN(exact) || exact <= 0 ? true : sp.level === exact;
  }

  function getFilteredSpellSelection(hero) {
    const learnedSet = new Set(hero ? hero.learned_spells : []);
    const rawQ = els.spellSearch.value.trim();
    const q = rawQ.toLowerCase();
    const hasActiveFilters =
      Boolean(q) ||
      state.spellSchoolFilter !== "all" ||
      state.spellLevelFilter !== "0" ||
      state.spellAdvOnly;

    const matched = [];
    const matchedLearnedIds = [];
    const matchedUnlearnedIds = [];
    const lvl13UnlearnedIds = [];
    const lvl14UnlearnedIds = [];

    for (let i = 0; i < state.spells.length; i++) {
      const sp = state.spells[i];
      const isLearned = learnedSet.has(sp.id);
      if (!isLearned) {
        if (sp.level >= 1 && sp.level <= 3) lvl13UnlearnedIds.push(sp.id);
        if (sp.level >= 1 && sp.level <= 4) lvl14UnlearnedIds.push(sp.id);
      }
      if (state.spellSchoolFilter !== "all" && !sp.schools.includes(state.spellSchoolFilter)) {
        continue;
      }
      if (!spellMatchesLevelFilter(sp, state.spellLevelFilter)) {
        continue;
      }
      if (state.spellAdvOnly && !sp.is_adventure) {
        continue;
      }
      if (q && !(sp._searchText || sp.name.toLowerCase()).includes(q)) continue;
      matched.push(sp);
      if (isLearned) {
        matchedLearnedIds.push(sp.id);
      } else {
        matchedUnlearnedIds.push(sp.id);
      }
    }

    return {
      rawQ,
      hasActiveFilters,
      matched,
      matchedLearnedIds,
      matchedUnlearnedIds,
      lvl13UnlearnedIds,
      lvl14UnlearnedIds,
    };
  }

  function resetSpellFilters() {
    disarmConfirmation("forget-filtered-spells");
    els.spellSearch.value = "";
    state.spellSchoolFilter = "all";
    state.spellLevelFilter = "0";
    state.spellAdvOnly = false;
    for (let i = 0; i < els.spellSchoolBtns.length; i++) {
      const b = els.spellSchoolBtns[i];
      b.classList.toggle("is-active", b.dataset.school === "all");
    }
    for (let i = 0; i < els.spellLevelBtns.length; i++) {
      const b = els.spellLevelBtns[i];
      b.classList.toggle("is-active", b.dataset.level === "0");
    }
    els.spellAdvOnlyBtn.classList.remove("is-active");
    els.spellAdvOnlyBtn.setAttribute("aria-pressed", "false");
    const hero = currentHero();
    if (hero) renderSpells(hero);
  }

  function renderSpells(hero) {
    els.spellbookBadgeText.textContent = hero.has_spellbook ? "Книга: есть" : "Книга: нет";
    els.spellbookBadge.classList.toggle("has-book", hero.has_spellbook);
    els.toggleSpellbookBtn.textContent = hero.has_spellbook ? "Снять книгу" : "Выдать книгу";
    const totalSpells = state.spells.length || 70;
    els.spellsLearnedCount.textContent = `${hero.learned_spells.length} / ${totalSpells}`;

    const learnedSet = new Set(hero.learned_spells);
    const availSet = new Set(hero.available_spells);

    const allLearned =
      hero.has_spellbook &&
      state.spells.length > 0 &&
      state.spells.every((sp) => learnedSet.has(sp.id));
    const allAdvLearned =
      hero.has_spellbook &&
      state.advSpells.length > 0 &&
      state.advSpells.every((sp) => learnedSet.has(sp.id));
    const hasAnyLearned = hero.learned_spells.length > 0;

    els.learnAllSpellsBtn.disabled = allLearned || state.isSpellBatchPending;
    els.learnAllSpellsBtn.title = allLearned
      ? "Все заклинания уже изучены"
      : "Выдать книгу и выучить все заклинания";
    els.learnAdvSpellsBtn.disabled = allAdvLearned || state.isSpellBatchPending;
    els.learnAdvSpellsBtn.title = allAdvLearned
      ? "Все походные заклинания уже в книге"
      : "Добавить все походные заклинания в книгу героя";
    els.clearSpellsBtn.disabled = !hasAnyLearned || state.isSpellBatchPending;
    els.clearSpellsBtn.title = hasAnyLearned
      ? "Удалить все изученные заклинания из книги"
      : "В книге нет изученных заклинаний";
    if (!hasAnyLearned) disarmConfirmation("clear-spells");

    const {
      rawQ,
      hasActiveFilters,
      matched,
      matchedLearnedIds,
      matchedUnlearnedIds,
      lvl13UnlearnedIds,
      lvl14UnlearnedIds,
    } = getFilteredSpellSelection(hero);

    if (els.spellResetFiltersBtn) {
      els.spellResetFiltersBtn.hidden = !hasActiveFilters;
    }

    if (els.spellBatchBar) {
      els.spellBatchBar.classList.toggle("is-filtered", hasActiveFilters);
    }
    if (els.spellBatchSummary) {
      if (hasActiveFilters) {
        const parts = [];
        if (state.spellSchoolFilter !== "all") {
          parts.push(SPELL_SCHOOL_LABELS[state.spellSchoolFilter] || state.spellSchoolFilter);
        }
        if (state.spellLevelFilter === "1-3") {
          parts.push("1–3 ур.");
        } else if (state.spellLevelFilter !== "0") {
          parts.push(`${state.spellLevelFilter} ур.`);
        }
        if (state.spellAdvOnly) {
          parts.push("Походные");
        }
        if (rawQ) {
          parts.push(`«${rawQ}»`);
        }
        parts.push(`показано ${matched.length} (изучено ${matchedLearnedIds.length})`);
        els.spellBatchSummary.textContent = parts.join(" · ");
      } else {
        els.spellBatchSummary.textContent = `Быстрый набор без фильтра · показано ${matched.length}`;
      }
    }

    if (hasActiveFilters) {
      if (els.learnLvl13SpellsBtn) els.learnLvl13SpellsBtn.hidden = true;
      if (els.learnLvl14SpellsBtn) els.learnLvl14SpellsBtn.hidden = true;
      if (els.learnFilteredSpellsBtn) els.learnFilteredSpellsBtn.hidden = false;
      if (els.forgetFilteredSpellsBtn) els.forgetFilteredSpellsBtn.hidden = false;
    } else {
      disarmConfirmation("forget-filtered-spells");
      if (els.learnLvl13SpellsBtn) els.learnLvl13SpellsBtn.hidden = false;
      if (els.learnLvl14SpellsBtn) els.learnLvl14SpellsBtn.hidden = false;
      if (els.learnFilteredSpellsBtn) els.learnFilteredSpellsBtn.hidden = true;
      if (els.forgetFilteredSpellsBtn) els.forgetFilteredSpellsBtn.hidden = true;
    }

    const busy = state.isSpellBatchPending;
    if (els.learnLvl13SpellsBtn) {
      const n13 = lvl13UnlearnedIds.length;
      els.learnLvl13SpellsBtn.textContent = `+ 1–3 ур. (${n13})`;
      els.learnLvl13SpellsBtn.disabled = busy || n13 === 0;
      els.learnLvl13SpellsBtn.title =
        n13 === 0
          ? "Все заклинания 1–3 уровня уже изучены"
          : `Выучить оставшиеся заклинания 1–3 уровня (${n13})`;
    }
    if (els.learnLvl14SpellsBtn) {
      const n14 = lvl14UnlearnedIds.length;
      els.learnLvl14SpellsBtn.textContent = `+ 1–4 ур. (${n14})`;
      els.learnLvl14SpellsBtn.disabled = busy || n14 === 0;
      els.learnLvl14SpellsBtn.title =
        n14 === 0
          ? "Все заклинания 1–4 уровня уже изучены"
          : `Выучить оставшиеся заклинания 1–4 уровня (${n14})`;
    }
    if (els.learnFilteredSpellsBtn) {
      const k = matchedUnlearnedIds.length;
      els.learnFilteredSpellsBtn.textContent = `+ Выучить показанные (${k})`;
      els.learnFilteredSpellsBtn.disabled = busy || k === 0;
      els.learnFilteredSpellsBtn.title =
        k === 0
          ? matched.length === 0
            ? "По текущему фильтру нет заклинаний"
            : "Все показанные заклинания уже изучены"
          : `Добавить показанные неизученные заклинания (${k})`;
    }
    if (els.forgetFilteredSpellsBtn) {
      const l = matchedLearnedIds.length;
      if (l < 10 && state.confirmStates.has("forget-filtered-spells")) {
        disarmConfirmation("forget-filtered-spells");
      }
      if (!state.confirmStates.has("forget-filtered-spells")) {
        els.forgetFilteredSpellsBtn.textContent = `Убрать показанные (${l})`;
      }
      els.forgetFilteredSpellsBtn.disabled = busy || l === 0;
      els.forgetFilteredSpellsBtn.title =
        l === 0
          ? "Среди показанных нет изученных заклинаний"
          : `Убрать показанные изученные заклинания (${l})`;
    }

    els.spellsGrid.textContent = "";

    if (matched.length === 0) {
      const empty = document.createElement("div");
      empty.className = "picker-empty";
      empty.style.gridColumn = "1 / -1";
      const txt = document.createElement("span");
      txt.textContent = "Заклинания по текущему фильтру не найдены";
      empty.appendChild(txt);
      if (hasActiveFilters) {
        const resetBtn = document.createElement("button");
        resetBtn.type = "button";
        resetBtn.className = "btn btn-ghost btn-sm picker-empty-action";
        resetBtn.textContent = "Сбросить фильтры";
        resetBtn.addEventListener("click", resetSpellFilters);
        empty.appendChild(resetBtn);
      }
      els.spellsGrid.appendChild(empty);
      return;
    }

    const frag = document.createDocumentFragment();
    for (let i = 0; i < matched.length; i++) {
      const sp = matched[i];
      const isLearned = learnedSet.has(sp.id);
      const isAvailOnly = !isLearned && availSet.has(sp.id);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "spell-card";
      if (isLearned) btn.classList.add("is-learned");
      if (isAvailOnly) btn.classList.add("is-avail-only");
      if (sp.is_adventure) btn.classList.add("is-adventure");

      if (sp.schools && sp.schools.length === 1 && SCHOOL_CSS_VAR[sp.schools[0]]) {
        btn.style.setProperty("--spell-accent", SCHOOL_CSS_VAR[sp.schools[0]]);
      } else if (sp.schools && sp.schools.length > 1) {
        btn.style.setProperty("--spell-accent", "var(--accent)");
      }

      if (isAvailOnly) {
        btn.title = `${sp.name} — доступно от артефакта/свитка (нажмите, чтобы выучить в книгу)`;
      } else {
        btn.title = isLearned ? `Убрать «${sp.name}» из книги` : `Выучить «${sp.name}»`;
      }

      const left = document.createElement("span");
      left.className = "spell-card-left";

      const chk = document.createElement("span");
      chk.className = "spell-check";
      chk.setAttribute("aria-hidden", "true");
      chk.textContent = isLearned ? "✓" : isAvailOnly ? "+" : "";

      const spIcon = createGameIcon("spells", sp.id, "spell-card-icon");

      const title = document.createElement("span");
      title.className = "spell-title";
      title.textContent = sp.name;

      const lvl = document.createElement("span");
      lvl.className = "spell-lvl";
      lvl.textContent = sp.is_adventure ? `Пох · ${sp.level}` : `Ур.${sp.level}`;

      if (spIcon) {
        left.append(chk, spIcon, title);
      } else {
        left.append(chk, title);
      }
      btn.append(left, lvl);
      btn.addEventListener("click", () => {
        if (btn.disabled) return;
        btn.disabled = true;
        toggleSpell(sp.id, !isLearned).then((ok) => {
          if (!ok && btn.isConnected) btn.disabled = false;
        });
      });
      frag.appendChild(btn);
    }
    els.spellsGrid.appendChild(frag);
  }

  /* ================================================================== */
  /* ARTIFACTS (3 GROUPS + 1-CLICK EQUIP, BACKPACK & TRANSFER)          */
  /* ================================================================== */
  function resolveArtTransferTarget(hero) {
    if (!hero || state.heroes.length < 2) {
      state.artTransferTargetIndex = null;
      return null;
    }
    if (state.artTransferTargetIndex !== null && state.artTransferTargetIndex !== hero.index) {
      const existing = state.heroesByIndex.get(state.artTransferTargetIndex);
      if (existing) return existing;
    }
    let bestSameOwner = null;
    let firstOther = null;
    for (let i = 0; i < state.heroes.length; i++) {
      const h = state.heroes[i];
      if (h.index === hero.index) continue;
      if (!firstOther) firstOther = h;
      if (h.owner === hero.owner) {
        if (
          !bestSameOwner ||
          (h.power ?? 0) > (bestSameOwner.power ?? 0) ||
          ((h.power ?? 0) === (bestSameOwner.power ?? 0) && (h.level ?? 0) > (bestSameOwner.level ?? 0)) ||
          ((h.power ?? 0) === (bestSameOwner.power ?? 0) &&
            (h.level ?? 0) === (bestSameOwner.level ?? 0) &&
            (h.experience ?? 0) > (bestSameOwner.experience ?? 0))
        ) {
          bestSameOwner = h;
        }
      }
    }
    const resolved = bestSameOwner || firstOther || null;
    state.artTransferTargetIndex = resolved ? resolved.index : null;
    return resolved;
  }

  function renderArtTransferBar(hero) {
    const target = resolveArtTransferTarget(hero);
    const select = els.artTransferTarget;
    if (select) {
      const sameOwner = [];
      const otherOwner = [];
      for (let i = 0; i < state.heroes.length; i++) {
        const h = state.heroes[i];
        if (!hero || h.index === hero.index) continue;
        if (h.owner === hero.owner) {
          sameOwner.push(h);
        } else {
          otherOwner.push(h);
        }
      }
      const sigParts = [hero ? String(hero.index) : "-"];
      const structParts = [hero ? String(hero.index) : "-"];
      for (let i = 0; i < sameOwner.length; i++) {
        const h = sameOwner[i];
        sigParts.push(`s:${h.index}:${h.name}:${h.level}:${h.backpack.length}`);
        structParts.push(`s:${h.index}`);
      }
      for (let i = 0; i < otherOwner.length; i++) {
        const h = otherOwner[i];
        sigParts.push(`o:${h.index}:${h.name}:${h.level}:${h.backpack.length}:${h.owner}`);
        structParts.push(`o:${h.index}:${h.owner}`);
      }
      const sig = sigParts.join("|");
      const structureSig = structParts.join("|");
      const isSelectFocused =
        typeof document.hasFocus === "function"
          ? document.hasFocus() && document.activeElement === select
          : document.activeElement === select;
      const shouldDeferRebuild =
        isSelectFocused &&
        select.options.length > 0 &&
        sameOwner.length + otherOwner.length > 0 &&
        structureSig === state.artTransferSelectStructureSig;

      if (sig !== state.artTransferSelectSig && !shouldDeferRebuild) {
        state.artTransferSelectSig = sig;
        state.artTransferSelectStructureSig = structureSig;
        select.textContent = "";
        if (sameOwner.length === 0 && otherOwner.length === 0) {
          const opt = document.createElement("option");
          opt.value = "";
          opt.textContent = "Нет других героев";
          opt.disabled = true;
          select.appendChild(opt);
        } else {
          const appendGroup = (label, list) => {
            if (list.length === 0) return;
            const grp = document.createElement("optgroup");
            grp.label = label;
            for (let i = 0; i < list.length; i++) {
              const h = list[i];
              const opt = document.createElement("option");
              opt.value = String(h.index);
              opt.textContent = `${h.name} (Ур. ${h.level} · ${h.backpack.length}/64)`;
              grp.appendChild(opt);
            }
            select.appendChild(grp);
          };
          appendGroup("Ваши герои", sameOwner);
          appendGroup("Другие герои", otherOwner);
        }
      }

      select.disabled = !target || state.isArtTransferPending;
      const targetVal = target ? String(target.index) : "";
      if (select.value !== targetVal) {
        select.value = targetVal;
      }
    }

    if (els.artTransferBpTag) {
      els.artTransferBpTag.classList.remove("is-warn", "is-err");
      if (!target) {
        els.artTransferBpTag.textContent = "Рюкзак: —";
        els.artTransferBpTag.title = "Нет героя-получателя";
      } else {
        const bpLen = target.backpack.length;
        els.artTransferBpTag.textContent = `Рюкзак: ${bpLen} / 64`;
        if (bpLen >= 64) {
          els.artTransferBpTag.classList.add("is-err");
          els.artTransferBpTag.title = `Рюкзак «${target.name}» заполнен`;
        } else if (bpLen >= 60) {
          els.artTransferBpTag.classList.add("is-warn");
          els.artTransferBpTag.title = `В рюкзаке «${target.name}» осталось ${64 - bpLen} сл.`;
        } else {
          els.artTransferBpTag.title = `Свободных слотов в рюкзаке «${target.name}»: ${64 - bpLen}`;
        }
      }
    }

    if (els.artTransferJumpBtn) {
      els.artTransferJumpBtn.disabled = !target;
      els.artTransferJumpBtn.title = target
        ? `Переключиться на героя «${target.name}» (можно вернуться обратно)`
        : "Нет героя-получателя";
    }

    return target;
  }

  function getArtifactTransferDisabledReason(hero, target, { sourceType, artifactId, locked, slotIndex }) {
    if (!target) return "Нет героя-получателя";
    if (locked) return "Слот заблокирован сборным артефактом";
    if (sourceType === "body" && (slotIndex === 16 || slotIndex === 17)) {
      return "Слот книги заклинаний или катапульты нельзя передать";
    }
    if (artifactId < 0) return "Пустой слот";
    if (NON_TRANSFERABLE_ARTIFACT_IDS.has(artifactId)) {
      return "Книга заклинаний и катапульта не передаются";
    }
    if (sourceType === "body" && COMBO_ARTIFACT_IDS.has(artifactId) && hero.has_locked_slots) {
      return "Сборный артефакт надет и блокирует слоты героя";
    }
    const isWarMachine =
      WAR_MACHINE_ARTIFACT_IDS.has(artifactId) ||
      (sourceType === "body" && (slotIndex === 13 || slotIndex === 14 || slotIndex === 15));
    if (isWarMachine && state.artTransferMode === "backpack") {
      return "Боевые машины нельзя положить в рюкзак — выберите режим «Авто»";
    }
    if (
      (state.artTransferMode === "backpack" || COMBO_ARTIFACT_IDS.has(artifactId)) &&
      target.backpack.length >= 64
    ) {
      return `Рюкзак получателя заполнен (64/64)`;
    }
    return "";
  }

  function getTransferAllBpState(hero, target) {
    const count = hero ? hero.backpack.length : 0;
    if (count === 0) {
      return { disabled: true, reason: "Рюкзак пуст" };
    }
    if (!target) {
      return { disabled: true, reason: "Нет героя-получателя" };
    }
    for (let i = 0; i < count; i++) {
      const id = hero.backpack[i].id;
      if (NON_TRANSFERABLE_ARTIFACT_IDS.has(id)) {
        return {
          disabled: true,
          reason: "В рюкзаке есть непередаваемый предмет (книга или катапульта)",
        };
      }
      if (WAR_MACHINE_ARTIFACT_IDS.has(id)) {
        return {
          disabled: true,
          reason: "В рюкзаке есть боевая машина — передайте её отдельно в режиме «Авто»",
        };
      }
    }
    const freeSlots = 64 - target.backpack.length;
    if (freeSlots < count) {
      return {
        disabled: true,
        reason: `Недостаточно места в рюкзаке получателя (свободно ${Math.max(0, freeSlots)} из ${count})`,
      };
    }
    return {
      disabled: false,
      reason: `Передать все предметы (${count}) → ${target.name}`,
    };
  }

  function updateArtBodyTransferBtn(hero, activeSlot, target = undefined) {
    if (!els.transferArtBtn || !hero || !activeSlot) return;
    const recipient = target !== undefined ? target : resolveArtTransferTarget(hero);
    const reason = getArtifactTransferDisabledReason(hero, recipient, {
      sourceType: "body",
      artifactId: activeSlot.id,
      locked: activeSlot.locked,
      slotIndex: activeSlot.slot,
    });
    els.transferArtBtn.disabled = Boolean(reason) || state.isArtTransferPending;
    els.transferArtBtn.title = reason
      ? reason
      : `Передать «${activeSlot.name}» → ${recipient.name}`;
  }

  function getDuplicateArtifactCount(hero) {
    if (!hero || !Array.isArray(hero.backpack) || hero.backpack.length === 0) return 0;
    const seen = new Set();
    const body = Array.isArray(hero.body_artifacts) ? hero.body_artifacts : [];
    for (let i = 0; i < body.length; i++) {
      const s = body[i];
      if (
        s &&
        !s.locked &&
        s.slot !== 16 &&
        s.slot !== 17 &&
        s.id >= 0 &&
        !NON_TRANSFERABLE_ARTIFACT_IDS.has(s.id)
      ) {
        seen.add(`${s.id}:${s.id === 1 ? s.subtype : -1}`);
      }
    }
    if (hero.has_spellbook && Array.isArray(hero.learned_spells)) {
      for (let i = 0; i < hero.learned_spells.length; i++) {
        seen.add(`1:${hero.learned_spells[i]}`);
      }
    }
    let dupCount = 0;
    for (let i = 0; i < hero.backpack.length; i++) {
      const item = hero.backpack[i];
      if (
        !item ||
        item.id < 0 ||
        NON_TRANSFERABLE_ARTIFACT_IDS.has(item.id) ||
        WAR_MACHINE_ARTIFACT_IDS.has(item.id)
      ) {
        continue;
      }
      const key = `${item.id}:${item.id === 1 ? item.subtype : -1}`;
      if (seen.has(key)) {
        dupCount++;
      } else {
        seen.add(key);
      }
    }
    return dupCount;
  }

  function getTransferDupsBpState(hero, target) {
    const count = getDuplicateArtifactCount(hero);
    if (count === 0) {
      return { disabled: true, count: 0, reason: "Дубликатов в рюкзаке нет" };
    }
    if (!target) {
      return { disabled: true, count, reason: "Нет героя-получателя" };
    }
    const freeSlots = 64 - target.backpack.length;
    if (freeSlots < count) {
      return {
        disabled: true,
        count,
        reason: `Недостаточно места в рюкзаке получателя (свободно ${Math.max(0, freeSlots)} из ${count})`,
      };
    }
    return {
      disabled: false,
      count,
      reason: `Передать лишние копии и свитки изученных заклинаний (${count}) → ${target.name}. Надетые и по 1 копии останутся.`,
    };
  }

  function updateTransferDupsBpBtn(hero, target = undefined) {
    if (!els.transferDupsBpBtn || !hero) return;
    const recipient = target !== undefined ? target : resolveArtTransferTarget(hero);
    const dupState = getTransferDupsBpState(hero, recipient);
    const armedDup = state.confirmStates.get("transfer-dups-bp");
    if (
      dupState.disabled ||
      dupState.count < 2 ||
      (armedDup && armedDup.token !== null && armedDup.token !== dupState.count)
    ) {
      disarmConfirmation("transfer-dups-bp");
    }
    if (!state.confirmStates.has("transfer-dups-bp")) {
      els.transferDupsBpBtn.textContent =
        dupState.count > 0 ? `Дубликаты (${dupState.count})` : "Передать дубликаты";
    }
    els.transferDupsBpBtn.disabled = dupState.disabled || state.isArtTransferPending;
    els.transferDupsBpBtn.title = dupState.reason;
  }

  function updateTransferAllBpBtn(hero, target = undefined) {
    if (!els.transferAllBpBtn || !hero) return;
    const recipient = target !== undefined ? target : resolveArtTransferTarget(hero);
    const bpState = getTransferAllBpState(hero, recipient);
    const armedAll = state.confirmStates.get("transfer-all-bp");
    if (
      bpState.disabled ||
      hero.backpack.length < 2 ||
      (armedAll && armedAll.token !== null && armedAll.token !== hero.backpack.length)
    ) {
      disarmConfirmation("transfer-all-bp");
    }
    if (!state.confirmStates.has("transfer-all-bp")) {
      els.transferAllBpBtn.textContent =
        hero.backpack.length > 0 ? `Передать всё (${hero.backpack.length})` : "Передать весь рюкзак";
    }
    els.transferAllBpBtn.disabled = bpState.disabled || state.isArtTransferPending;
    els.transferAllBpBtn.title = bpState.reason;
  }

  function updateArtTransferDependentUI(hero) {
    if (!hero) return;
    const target = renderArtTransferBar(hero);
    const activeSlot =
      hero.body_artifacts.find((s) => s.slot === state.selectedBodySlot) || hero.body_artifacts[0];
    if (activeSlot) {
      updateArtBodyTransferBtn(hero, activeSlot, target);
    }
    updateTransferDupsBpBtn(hero, target);
    updateTransferAllBpBtn(hero, target);
    const rows = els.backpackList.querySelectorAll(".backpack-item");
    for (let i = 0; i < rows.length; i++) {
      const btn = rows[i].querySelector(".icon-action-btn");
      const item = hero.backpack[i];
      if (!btn || !item) continue;
      const reason = getArtifactTransferDisabledReason(hero, target, {
        sourceType: "backpack",
        artifactId: item.id,
        locked: false,
        slotIndex: item.bp_index,
      });
      btn.disabled = Boolean(reason) || state.isArtTransferPending;
      btn.title = reason ? reason : `Передать «${item.name}» → ${target.name}`;
      btn.setAttribute(
        "aria-label",
        reason ? reason : `Передать ${item.name} герою ${target.name}`
      );
    }
  }

  function renderArtEquipList(hero, bySlot = null, { preserveScroll = true } = {}) {
    const prevEquipScroll = preserveScroll ? els.artEquipList.scrollTop : 0;
    const slotMap = bySlot || new Map(hero.body_artifacts.map((s) => [s.slot, s]));
    const activeSlot = slotMap.get(state.selectedBodySlot) || hero.body_artifacts[0];
    if (!activeSlot) return;

    els.artSlotTitle.textContent = `Слот: ${activeSlot.slot_name}`;
    els.artSlotCurrent.textContent = activeSlot.locked
      ? "Заблокирован сборным артефактом"
      : activeSlot.id >= 0
        ? activeSlot.name
        : "Пустой слот";
    els.artSlotLockMsg.hidden = !activeSlot.locked;
    els.unequipArtBtn.disabled = activeSlot.locked || activeSlot.id < 0;
    els.artEquipSearch.disabled = activeSlot.locked;
    updateArtBodyTransferBtn(hero, activeSlot, resolveArtTransferTarget(hero));

    const q = els.artEquipSearch.value.trim().toLowerCase();
    els.artEquipList.textContent = "";

    const slotCandidates = state.artifactsBySlot.get(activeSlot.slot) || [];
    const compatible = [];
    for (let i = 0; i < slotCandidates.length; i++) {
      const a = slotCandidates[i];
      if (q && !(a._nameLower || a.name.toLowerCase()).includes(q)) continue;
      compatible.push(a);
    }

    if (compatible.length === 0) {
      const empty = document.createElement("div");
      empty.className = "picker-empty";
      empty.textContent = "Подходящие артефакты не найдены";
      els.artEquipList.appendChild(empty);
    } else {
      const frag = document.createDocumentFragment();
      for (let i = 0; i < compatible.length; i++) {
        const a = compatible[i];
        const isEquipped = activeSlot.id === a.id && !activeSlot.locked;
        const opt = document.createElement("button");
        opt.type = "button";
        opt.className = "picker-option";
        opt.setAttribute("role", "option");
        opt.setAttribute("aria-selected", isEquipped ? "true" : "false");
        if (isEquipped) opt.classList.add("is-selected");
        opt.disabled = activeSlot.locked;
        opt.title = activeSlot.locked ? "Слот заблокирован сборным артефактом" : `Надеть «${a.name}»`;

        const artIcon = createGameIcon("artifacts", a.id, "picker-option-icon");

        const nm = document.createElement("span");
        nm.className = "picker-option-name";
        nm.textContent = a.name;

        const meta = document.createElement("span");
        meta.className = "picker-option-meta";
        meta.textContent = isEquipped ? "Надет" : "Надеть";

        if (artIcon) {
          opt.append(artIcon, nm, meta);
        } else {
          opt.append(nm, meta);
        }
        opt.addEventListener("click", () => {
          if (!activeSlot.locked && !isEquipped) equipArtifact(a.id);
        });
        frag.appendChild(opt);
      }
      els.artEquipList.appendChild(frag);
    }
    els.artEquipList.scrollTop = prevEquipScroll;
  }

  function renderArtBpCatalog(hero, { preserveScroll = true } = {}) {
    const prevBpCatalogScroll = preserveScroll ? els.artBpList.scrollTop : 0;
    const bpFull = hero.backpack.length >= 64;
    const bpQ = els.artBpSearch.value.trim().toLowerCase();
    els.artBpList.textContent = "";

    const bpChoices = [];
    for (let i = 0; i < state.nonScrollArtifacts.length; i++) {
      const a = state.nonScrollArtifacts[i];
      if (bpQ && !(a._searchText || `${a.name} ${a.slot_label}`.toLowerCase()).includes(bpQ)) continue;
      bpChoices.push(a);
    }

    if (bpChoices.length === 0) {
      const empty = document.createElement("div");
      empty.className = "picker-empty";
      empty.textContent = "Артефакты не найдены";
      els.artBpList.appendChild(empty);
    } else {
      const frag = document.createDocumentFragment();
      for (let i = 0; i < bpChoices.length; i++) {
        const a = bpChoices[i];
        const opt = document.createElement("button");
        opt.type = "button";
        opt.className = "picker-option";
        opt.setAttribute("role", "option");
        opt.disabled = bpFull;
        opt.title = bpFull ? "Рюкзак заполнен (64/64)" : `Добавить «${a.name}» в рюкзак`;

        const artIcon = createGameIcon("artifacts", a.id, "picker-option-icon");

        const nm = document.createElement("span");
        nm.className = "picker-option-name";
        nm.textContent = a.name;

        const meta = document.createElement("span");
        meta.className = "picker-option-meta";
        meta.textContent = a.slot_label;

        if (artIcon) {
          opt.append(artIcon, nm, meta);
        } else {
          opt.append(nm, meta);
        }
        opt.addEventListener("click", () => {
          if (!bpFull) addBackpackArtifact(a.id);
        });
        frag.appendChild(opt);
      }
      els.artBpList.appendChild(frag);
    }
    els.artBpList.scrollTop = prevBpCatalogScroll;
  }

  function renderArtifacts(hero) {
    const prevBpInvScroll = els.backpackList.scrollTop;
    const transferTarget = renderArtTransferBar(hero);

    els.bodySlotsGrid.textContent = "";
    const bySlot = new Map(hero.body_artifacts.map((s) => [s.slot, s]));
    if (els.equippedArtCount) {
      let eqCount = 0;
      for (let i = 0; i < hero.body_artifacts.length; i++) {
        const s = hero.body_artifacts[i];
        if (s.id >= 0 && !s.locked) eqCount++;
      }
      els.equippedArtCount.textContent = `${eqCount} / ${hero.body_artifacts.length}`;
    }

    const bodyFrag = document.createDocumentFragment();
    for (let g = 0; g < BODY_SLOT_GROUPS.length; g++) {
      const grp = BODY_SLOT_GROUPS[g];
      const groupWrap = document.createElement("div");
      groupWrap.className = "slot-group";

      const title = document.createElement("div");
      title.className = "slot-group-title";
      title.textContent = grp.title;

      const grid = document.createElement("div");
      grid.className = "slot-group-grid";

      for (let j = 0; j < grp.slots.length; j++) {
        const slotIdx = grp.slots[j];
        const slot = bySlot.get(slotIdx);
        if (!slot) continue;

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "art-slot-btn";
        btn.dataset.bodySlot = String(slot.slot);
        if (slot.slot === state.selectedBodySlot) btn.classList.add("is-selected");
        if (slot.locked) {
          btn.classList.add("is-locked");
        } else if (slot.id < 0) {
          btn.classList.add("is-empty");
        }

        const lbl = document.createElement("span");
        lbl.className = "art-slot-label";
        lbl.textContent = slot.slot_name;

        const val = document.createElement("span");
        val.className = "art-slot-val";
        const displayVal = slot.locked ? "Занят сборным" : slot.id >= 0 ? slot.name : "Пусто";
        val.textContent = displayVal;
        btn.title = `${slot.slot_name}: ${displayVal}`;

        const artIcon = !slot.locked && slot.id >= 0 ? createGameIcon("artifacts", slot.id, "art-slot-icon") : null;
        if (artIcon) {
          const textWrap = document.createElement("span");
          textWrap.className = "art-slot-text";
          textWrap.append(lbl, val);
          btn.classList.add("has-icon");
          btn.append(artIcon, textWrap);
        } else {
          btn.append(lbl, val);
        }
        btn.addEventListener("click", () => {
          const changed = state.selectedBodySlot !== slot.slot;
          state.selectedBodySlot = slot.slot;
          if (changed && els.artEquipSearch.value !== "") {
            els.artEquipSearch.value = "";
          }
          els.bodySlotsGrid.querySelectorAll(".art-slot-btn").forEach((el) => {
            el.classList.toggle("is-selected", Number(el.dataset.bodySlot) === slot.slot);
          });
          renderArtEquipList(hero, bySlot, { preserveScroll: !changed });
          if (!slot.locked) {
            els.artEquipSearch.focus();
          }
        });
        grid.appendChild(btn);
      }

      groupWrap.append(title, grid);
      bodyFrag.appendChild(groupWrap);
    }
    els.bodySlotsGrid.appendChild(bodyFrag);

    renderArtEquipList(hero, bySlot, { preserveScroll: true });
    renderArtBpCatalog(hero, { preserveScroll: true });

    // Backpack inventory
    els.backpackCount.textContent = `${hero.backpack.length} / 64`;
    updateTransferDupsBpBtn(hero, transferTarget);
    updateTransferAllBpBtn(hero, transferTarget);
    els.backpackList.textContent = "";

    if (hero.backpack.length === 0) {
      const p = document.createElement("div");
      p.className = "picker-empty";
      p.style.gridColumn = "1 / -1";
      p.textContent = "Рюкзак пуст.";
      els.backpackList.appendChild(p);
    } else {
      const bpInvFrag = document.createDocumentFragment();
      for (let i = 0; i < hero.backpack.length; i++) {
        const item = hero.backpack[i];
        const row = document.createElement("div");
        row.className = "backpack-item";

        const artIcon = createGameIcon("artifacts", item.id, "backpack-item-icon");

        const nm = document.createElement("span");
        nm.className = "backpack-item-name";
        nm.textContent = item.name;
        nm.title = item.name;

        const actions = document.createElement("div");
        actions.className = "backpack-item-actions";

        const transferReason = getArtifactTransferDisabledReason(hero, transferTarget, {
          sourceType: "backpack",
          artifactId: item.id,
          locked: false,
          slotIndex: item.bp_index,
        });
        const trBtn = document.createElement("button");
        trBtn.type = "button";
        trBtn.className = "icon-action-btn";
        trBtn.innerHTML = ICONS.transfer;
        trBtn.disabled = Boolean(transferReason) || state.isArtTransferPending;
        trBtn.title = transferReason
          ? transferReason
          : `Передать «${item.name}» → ${transferTarget.name}`;
        trBtn.setAttribute(
          "aria-label",
          transferReason
            ? transferReason
            : `Передать ${item.name} герою ${transferTarget.name}`
        );
        trBtn.addEventListener("click", () => {
          const curHero = currentHero();
          const curTarget = resolveArtTransferTarget(curHero);
          if (!curHero || !curTarget || trBtn.disabled) return;
          trBtn.disabled = true;
          transferArtifact({
            fromHeroIndex: curHero.index,
            toHeroIndex: curTarget.index,
            sourceType: "backpack",
            sourceIndex: item.bp_index,
            targetMode: state.artTransferMode,
            expectedArtifactId: item.id,
            expectedSubtype: item.subtype,
          });
        });

        const del = document.createElement("button");
        del.type = "button";
        del.className = "icon-remove-btn";
        del.innerHTML = ICONS.close;
        del.title = `Убрать «${item.name}» из рюкзака`;
        del.setAttribute("aria-label", `Убрать ${item.name} из рюкзака`);
        del.addEventListener("click", () => {
          if (del.disabled) return;
          del.disabled = true;
          removeBackpackArtifact(item.bp_index).then((ok) => {
            if (!ok && del.isConnected) del.disabled = false;
          });
        });

        actions.append(trBtn, del);
        if (artIcon) {
          row.append(artIcon, nm, actions);
        } else {
          row.append(nm, actions);
        }
        bpInvFrag.appendChild(row);
      }
      els.backpackList.appendChild(bpInvFrag);
    }

    els.backpackList.scrollTop = prevBpInvScroll;
  }

  /* ================================================================== */
  /* PLAYER RESOURCES                                                   */
  /* ================================================================== */
  function renderResources({ liveSync = false, fromFocus = false } = {}) {
    if (state.players.length === 0) {
      disarmConfirmation("revert-resources");
      state.selectedResourceOwner = null;
      state.renderedResourcePlayersKey = "";
      state.resourceCardEls = [];
      state.resourceInputEls = [];
      state.lastSyncedResValues = null;
      state.dirtyResources.clear();
      els.playerTabs.textContent = "";
      els.resourcesGrid.textContent = "";
      els.applyResBtn.disabled = true;
      els.revertResBtn.disabled = true;
      const p = document.createElement("p");
      p.className = "section-hint";
      p.textContent = "Данные игроков не найдены.";
      els.resourcesGrid.appendChild(p);
      updateDirtyIndicators();
      return;
    }

    els.applyResBtn.disabled = false;
    els.revertResBtn.disabled = false;

    if (!state.playersByOwner.has(state.selectedResourceOwner)) {
      const hero = currentHero();
      if (hero && state.playersByOwner.has(hero.owner)) {
        state.selectedResourceOwner = hero.owner;
      } else {
        state.selectedResourceOwner = state.players[0].owner;
      }
      state.dirtyResources.clear();
      state.lastSyncedResValues = null;
    }

    const activePl = state.playersByOwner.get(state.selectedResourceOwner);
    if (!activePl) return;

    const playersKey =
      state.players
        .map((p) => `${p.owner}:${p.is_active_player ? 1 : 0}:${p.owner_name}`)
        .join(",") + `|${state.selectedResourceOwner}`;
    const canUpdateInPlace =
      state.resourceInputEls.length === 7 && state.renderedResourcePlayersKey === playersKey;

    if (canUpdateInPlace) {
      for (let i = 0; i < 7; i++) {
        const input = state.resourceInputEls[i];
        const newVal = activePl.resources[i] ?? 0;
        const prevVal = state.lastSyncedResValues ? state.lastSyncedResValues[i] : null;
        const qKey = `${activePl.owner}:${i}`;
        if (state.queuedResourceValues.has(qKey)) {
          continue;
        }
        if (!liveSync) {
          if (input) input.value = String(newVal);
          state.dirtyResources.delete(i);
        } else {
          syncInputValue(input, newVal, prevVal, state.dirtyResources, i, { fromFocus });
        }
      }
      state.lastSyncedResValues = activePl.resources.slice(0, 7);
      updateDirtyIndicators();
      return;
    }

    els.playerTabs.textContent = "";
    els.resourcesGrid.textContent = "";

    const tabsFrag = document.createDocumentFragment();
    for (let pIdx = 0; pIdx < state.players.length; pIdx++) {
      const pl = state.players[pIdx];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "player-tab";
      btn.setAttribute("role", "tab");
      const isSel = pl.owner === state.selectedResourceOwner;
      btn.setAttribute("aria-selected", isSel ? "true" : "false");
      if (isSel) btn.classList.add("is-selected");
      btn.style.setProperty("--owner-color", pl.owner_color || "#8e98ad");
      btn.title = pl.is_active_player ? `${pl.owner_name} (активный игрок)` : pl.owner_name;

      if (pl.is_active_player) {
        const starWrap = document.createElement("span");
        starWrap.className = "hero-star-wrap";
        starWrap.innerHTML = ICONS.star;
        btn.appendChild(starWrap);
      }

      const txt = document.createElement("span");
      txt.textContent = pl.owner_name;
      btn.appendChild(txt);

      btn.addEventListener("click", () => {
        if (state.selectedResourceOwner !== pl.owner) {
          disarmAllConfirmations();
          state.selectedResourceOwner = pl.owner;
          state.dirtyResources.clear();
          state.lastSyncedResValues = null;
          renderResources();
          if (state.connected) {
            syncState({ fromFocus: false });
          }
        }
      });
      tabsFrag.appendChild(btn);
    }
    els.playerTabs.appendChild(tabsFrag);

    const names =
      state.resourceNames.length === 7
        ? state.resourceNames
        : ["Дерево", "Ртуть", "Руда", "Сера", "Кристаллы", "Самоцветы", "Золото"];

    const cardsFrag = document.createDocumentFragment();
    const cardEls = new Array(7);
    const inputEls = new Array(7);
    for (let i = 0; i < 7; i++) {
      const card = document.createElement("div");
      card.className = i === 6 ? "resource-card resource-card-gold" : "resource-card";
      card.dataset.resCard = String(i);

      const head = document.createElement("div");
      head.className = "resource-head";

      const labelWrap = document.createElement("div");
      labelWrap.className = "resource-label-wrap";

      const resIcon = createGameIcon("resources", i, "resource-icon");

      const lbl = document.createElement("label");
      lbl.setAttribute("for", `res-input-${i}`);
      lbl.textContent = names[i];

      if (resIcon) {
        labelWrap.append(resIcon, lbl);
      } else {
        const swatch = document.createElement("span");
        swatch.className = "resource-swatch";
        swatch.style.backgroundColor = RESOURCE_COLORS[i] || "#8e98ad";
        labelWrap.append(swatch, lbl);
      }

      const quick = document.createElement("div");
      quick.className = "resource-quick";
      const deltas = i === 6 ? [10000, 100000] : [100, 1000];
      const deltaLabels = i === 6 ? ["+10K", "+100K"] : ["+100", "+1K"];

      const input = document.createElement("input");
      input.type = "text";
      input.inputMode = "numeric";
      input.id = `res-input-${i}`;
      input.className = "input num-input";
      input.value = String(activePl.resources[i] ?? 0);
      input.dataset.resIndex = String(i);
      input.addEventListener("input", () => {
        const curPl = state.playersByOwner.get(state.selectedResourceOwner);
        const qKey = `${state.selectedResourceOwner}:${i}`;
        const liveVal = state.queuedResourceValues.has(qKey)
          ? String(state.queuedResourceValues.get(qKey))
          : curPl
            ? String(curPl.resources[i] ?? 0)
            : "";
        if (input.value.trim() === liveVal) {
          state.dirtyResources.delete(i);
        } else {
          state.dirtyResources.add(i);
        }
        updateDirtyIndicators();
      });
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.isComposing) {
          e.preventDefault();
          applyResources();
        }
      });

      deltas.forEach((d, idx) => {
        const qb = document.createElement("button");
        qb.type = "button";
        qb.className = "quick-pill";
        qb.textContent = deltaLabels[idx];
        qb.title = `Мгновенно добавить ${deltaLabels[idx]} (${names[i]})`;
        qb.addEventListener("click", () => {
          quickIncrementResource(i, d, `${names[i]} ${deltaLabels[idx]}`);
        });
        quick.appendChild(qb);
      });

      head.append(labelWrap, quick);
      card.append(head, input);
      cardEls[i] = card;
      inputEls[i] = input;
      cardsFrag.appendChild(card);
    }
    els.resourcesGrid.appendChild(cardsFrag);

    state.resourceCardEls = cardEls;
    state.resourceInputEls = inputEls;
    state.dirtyResources.clear();
    state.renderedResourcePlayersKey = playersKey;
    state.lastSyncedResValues = activePl.resources.slice(0, 7);
    updateDirtyIndicators();
  }

  /* ================================================================== */
  /* GRAIL & WORLD MAP                                                  */
  /* ================================================================== */
  const TERRAIN_COLORS = {
    0: [120, 92, 60],   // Dirt
    1: [200, 180, 120], // Sand
    2: [62, 124, 51],   // Grass
    3: [200, 216, 230], // Snow
    4: [70, 96, 80],    // Swamp
    5: [148, 120, 76],  // Rough
    6: [100, 76, 56],   // Subterranean
    7: [102, 56, 46],   // Lava
    8: [32, 80, 140],   // Water
    9: [22, 18, 22],    // Rock
    10: [91, 132, 71],  // Highlands
    11: [124, 92, 74],  // Wasteland
  };

  function decodeMapLayers(mapData) {
    if (!mapData || !Array.isArray(mapData.layers) || typeof atob !== "function") {
      return [];
    }
    return mapData.layers.map((b64) => {
      const bin = atob(b64);
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) {
        arr[i] = bin.charCodeAt(i);
      }
      return arr;
    });
  }

  function compassSector(x, y, mapSize) {
    if (!mapSize) return "";
    const col = x < mapSize / 3 ? 0 : x < (mapSize * 2) / 3 ? 1 : 2;
    const row = y < mapSize / 3 ? 0 : y < (mapSize * 2) / 3 ? 1 : 2;
    const labels = [
      ["Северо-запад", "Север", "Северо-восток"],
      ["Запад", "Центр", "Восток"],
      ["Юго-запад", "Юг", "Юго-восток"],
    ];
    return labels[row][col];
  }

  function directionText(dx, dy) {
    const parts = [];
    if (dx > 0) parts.push(`${dx} вправо`);
    else if (dx < 0) parts.push(`${Math.abs(dx)} влево`);
    if (dy > 0) parts.push(`${dy} вниз`);
    else if (dy < 0) parts.push(`${Math.abs(dy)} вверх`);
    return parts.length > 0 ? parts.join(", ") : "прямо на клетке Грааля!";
  }

  function addGrailChip(text) {
    const chip = document.createElement("span");
    chip.className = "grail-chip";
    chip.textContent = text;
    els.grailChips.appendChild(chip);
  }

  function renderGrailHint(hero) {
    const mapData = state.map;
    els.grailChips.textContent = "";

    if (!mapData || !mapData.grail) {
      els.grailHintBox.classList.add("is-missing");
      els.grailCoordsTitle.textContent = "Данные карты недоступны";
      els.grailHeroHint.textContent = "Нажмите «Обновить», чтобы прочитать карту из памяти игры.";
      els.grailFocusBtn.disabled = true;
      return;
    }

    const g = mapData.grail;
    const layerLabel = g.z === 1 ? "Подземелье" : "Наземный мир";

    if (!g.has_grail) {
      els.grailHintBox.classList.add("is-missing");
      els.grailCoordsTitle.textContent = "Грааль отсутствует или уже выкопан";
      els.grailHeroHint.textContent = "На текущей карте активная точка Грааля не найдена.";
      els.grailFocusBtn.disabled = true;
      els.grailFocusBtn.textContent = "Показать на карте";
      els.grailFocusBtn.classList.remove("btn-primary");
      els.grailFocusBtn.classList.add("btn-secondary");
      addGrailChip(`Карта: ${mapData.map_size}×${mapData.map_size}`);
      return;
    }

    els.grailHintBox.classList.remove("is-missing");
    els.grailFocusBtn.disabled = false;
    const onOtherLayer = state.mapLayer !== (g.z === 1 ? 1 : 0);
    els.grailFocusBtn.textContent = onOtherLayer
      ? g.z === 1
        ? "Перейти в Подземелье"
        : "Перейти на поверхность"
      : "Подсветить Грааль";
    els.grailFocusBtn.classList.toggle("btn-primary", onOtherLayer);
    els.grailFocusBtn.classList.toggle("btn-secondary", !onOtherLayer);
    els.grailCoordsTitle.textContent = `Грааль: X ${g.x}, Y ${g.y} · ${layerLabel}`;

    const sector = compassSector(g.x, g.y, mapData.map_size);
    if (sector) addGrailChip(`Сектор: ${sector}`);
    if (g.land_name) addGrailChip(`Почва: ${g.land_name}`);
    addGrailChip(`Карта: ${mapData.map_size}×${mapData.map_size}`);
    addGrailChip(mapData.has_underground ? "2 уровня" : "1 уровень");

    if (hero && Number.isInteger(hero.x) && Number.isInteger(hero.y)) {
      if (hero.x < 0 || hero.y < 0 || (hero.z !== 0 && hero.z !== 1)) {
        els.grailHeroHint.textContent = `Герой ${hero.name} находится в гарнизоне (не на карте).`;
      } else {
        const dx = g.x - hero.x;
        const dy = g.y - hero.y;
        const dist = Math.hypot(dx, dy);
        const heroLayer = hero.z === 1 ? "Подземелье" : "Наземный мир";
        if (hero.z !== g.z) {
          els.grailHeroHint.textContent =
            `Герой ${hero.name} (${hero.x}, ${hero.y}, ${heroLayer}) на другом уровне — перейдите к цели (${directionText(dx, dy)}).`;
        } else if (dx === 0 && dy === 0) {
          els.grailHeroHint.textContent = `Герой ${hero.name} стоит прямо на клетке Грааля — можно копать!`;
        } else {
          els.grailHeroHint.textContent =
            `От героя ${hero.name} (${hero.x}, ${hero.y}): ${directionText(dx, dy)} (≈ ${dist.toFixed(1)} кл.).`;
        }
      }
    } else {
      els.grailHeroHint.textContent = "Выберите героя слева или кликните по нему на карте для расчёта пути.";
    }
  }

  function renderGrailMap() {
    const hero = currentHero();
    renderGrailHint(hero);

    const mapData = state.map;
    const hasUnder = Boolean(mapData?.has_underground);
    if (!hasUnder && state.mapLayer === 1) {
      state.mapLayer = 0;
    }

    const g = mapData?.grail;
    els.mapLayer0Btn.textContent = g?.has_grail && g.z === 0 ? "★ Наземный мир" : "Наземный мир";
    els.mapLayer1Btn.textContent = g?.has_grail && g.z === 1 ? "★ Подземелье" : "Подземелье";
    els.mapLayer1Btn.disabled = !hasUnder;
    els.mapLayer0Btn.classList.toggle("is-active", state.mapLayer === 0);
    els.mapLayer1Btn.classList.toggle("is-active", state.mapLayer === 1);
    els.mapLayer0Btn.setAttribute("aria-selected", state.mapLayer === 0 ? "true" : "false");
    els.mapLayer1Btn.setAttribute("aria-selected", state.mapLayer === 1 ? "true" : "false");

    const canvas = els.grailCanvas;
    if (!canvas || typeof canvas.getContext !== "function") return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const size = mapData?.map_size || 0;
    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = "#0b0d11";
    ctx.fillRect(0, 0, w, h);

    if (!size) return;

    const layerData = state.decodedLayers[state.mapLayer];
    if (layerData && layerData.length === size * size) {
      let offCanvas = state.terrainCache[state.mapLayer];
      if (!offCanvas || offCanvas.width !== size || offCanvas.height !== size) {
        offCanvas = document.createElement("canvas");
        offCanvas.width = size;
        offCanvas.height = size;
        const offCtx = offCanvas.getContext("2d");
        if (offCtx) {
          const img = offCtx.createImageData(size, size);
          const buf = img.data;
          for (let i = 0; i < layerData.length; i++) {
            const rgb = TERRAIN_COLORS[layerData[i]] || [80, 80, 80];
            const p = i * 4;
            buf[p] = rgb[0];
            buf[p + 1] = rgb[1];
            buf[p + 2] = rgb[2];
            buf[p + 3] = 255;
          }
          offCtx.putImageData(img, 0, 0);
          state.terrainCache[state.mapLayer] = offCanvas;
        } else {
          offCanvas = null;
        }
      }
      if (offCanvas) {
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(offCanvas, 0, 0, w, h);
      }
    }

    const scale = w / size;

    if (els.mapShowGrid.checked && size > 0) {
      ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
      ctx.lineWidth = 1;
      const step = Math.max(12, Math.round(size / 6));
      ctx.beginPath();
      for (let c = step; c < size; c += step) {
        const pos = Math.round(c * scale) + 0.5;
        ctx.moveTo(pos, 0);
        ctx.lineTo(pos, h);
        ctx.moveTo(0, pos);
        ctx.lineTo(w, pos);
      }
      ctx.stroke();
    }

    if (els.mapShowTowns.checked && Array.isArray(mapData?.towns)) {
      const ts = Math.max(6, scale * 2.2);
      for (const town of mapData.towns) {
        if (town.z !== state.mapLayer) continue;
        const cx = (town.x + 0.5) * scale;
        const cy = (town.y + 0.5) * scale;
        ctx.fillStyle = "#0b0e14";
        ctx.fillRect(cx - ts / 2 - 1, cy - ts / 2 - 1, ts + 2, ts + 2);
        ctx.fillStyle = town.owner_color || "#8e98ad";
        ctx.fillRect(cx - ts / 2, cy - ts / 2, ts, ts);
      }
    }

    if (els.mapShowHeroes.checked) {
      const visibleHeroes = state.heroes.filter(
        (hm) => hm.z === state.mapLayer && hm.x >= 0 && hm.y >= 0
      );
      visibleHeroes.sort((a, b) => {
        const aSel = hero && a.index === hero.index ? 1 : 0;
        const bSel = hero && b.index === hero.index ? 1 : 0;
        return aSel - bSel;
      });
      for (const hm of visibleHeroes) {
        const cx = (hm.x + 0.5) * scale;
        const cy = (hm.y + 0.5) * scale;
        const isSel = hero && hm.index === hero.index;
        const r = Math.max(isSel ? 5 : 3.5, scale * (isSel ? 1.5 : 1.05));
        ctx.beginPath();
        ctx.arc(cx, cy, r + 1.5, 0, Math.PI * 2);
        ctx.fillStyle = isSel ? "#ffffff" : "#0b0e14";
        ctx.fill();

        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.fillStyle = hm.owner_color || "#8e98ad";
        ctx.fill();
      }
    }

    if (g?.has_grail && g.z === state.mapLayer) {
      const gx = (g.x + 0.5) * scale;
      const gy = (g.y + 0.5) * scale;

      ctx.save();
      ctx.strokeStyle = "rgba(255, 224, 92, 0.45)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.moveTo(0, gy);
      ctx.lineTo(w, gy);
      ctx.stroke();
      ctx.restore();

      ctx.beginPath();
      ctx.arc(gx, gy, Math.max(8, scale * 2.5), 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(255, 214, 70, 0.9)";
      ctx.lineWidth = 2;
      ctx.stroke();

      const arm = Math.max(6, scale * 1.8);
      ctx.strokeStyle = "#141008";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.moveTo(gx - arm, gy - arm);
      ctx.lineTo(gx + arm, gy + arm);
      ctx.moveTo(gx + arm, gy - arm);
      ctx.lineTo(gx - arm, gy + arm);
      ctx.stroke();

      ctx.strokeStyle = "#ffd84d";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(gx - arm, gy - arm);
      ctx.lineTo(gx + arm, gy + arm);
      ctx.moveTo(gx + arm, gy - arm);
      ctx.lineTo(gx - arm, gy + arm);
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(gx, gy, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.fill();

      const now = Date.now();
      if (now < state.grailPingUntil && state.activeTab === "grail") {
        const progress = 1 - (state.grailPingUntil - now) / 900;
        const ringR = Math.max(10, scale * 2.5) + progress * 34;
        ctx.save();
        ctx.beginPath();
        ctx.arc(gx, gy, ringR, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(255, 216, 77, ${(1 - progress) * 0.9})`;
        ctx.lineWidth = 2.5;
        ctx.stroke();
        ctx.restore();
        if (!state.grailPingRaf && typeof requestAnimationFrame === "function") {
          state.grailPingRaf = requestAnimationFrame(() => {
            state.grailPingRaf = null;
            if (state.activeTab === "grail") {
              renderGrailMap();
            }
          });
        }
      }
    }
  }

  function findNearestMapEntity(items, x, y, hitRadius) {
    let best = null;
    let bestDistSq = Infinity;
    for (const item of items) {
      if (item.z !== state.mapLayer || item.x < 0 || item.y < 0) continue;
      const dx = item.x - x;
      const dy = item.y - y;
      if (Math.abs(dx) <= hitRadius && Math.abs(dy) <= hitRadius) {
        const dSq = dx * dx + dy * dy;
        if (dSq < bestDistSq) {
          bestDistSq = dSq;
          best = item;
        }
      }
    }
    return best;
  }

  function mapCellFromEvent(clientX, clientY) {
    const mapData = state.map;
    const canvas = els.grailCanvas;
    if (!mapData || !mapData.map_size || !canvas || typeof canvas.getBoundingClientRect !== "function") {
      return null;
    }
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const rx = Math.max(0, Math.min(rect.width - 1, clientX - rect.left));
    const ry = Math.max(0, Math.min(rect.height - 1, clientY - rect.top));
    const x = Math.min(mapData.map_size - 1, Math.floor((rx / rect.width) * mapData.map_size));
    const y = Math.min(mapData.map_size - 1, Math.floor((ry / rect.height) * mapData.map_size));
    const hitRadius = Math.max(1, Math.round((7 / rect.width) * mapData.map_size));
    return { x, y, hitRadius };
  }

  function handleMapHover(clientX, clientY) {
    const cell = mapCellFromEvent(clientX, clientY);
    if (!cell) return;
    const { x, y, hitRadius } = cell;
    const cellKey = `${state.mapLayer}:${x}:${y}:${els.mapShowHeroes.checked ? 1 : 0}:${els.mapShowTowns.checked ? 1 : 0}`;
    if (cellKey === state.lastHoveredCellKey) return;
    state.lastHoveredCellKey = cellKey;
    const mapData = state.map;

    const layer = state.decodedLayers[state.mapLayer];
    const landId = layer ? layer[y * mapData.map_size + x] : null;
    const landName = landId !== null ? mapData.terrain_names?.[String(landId)] || `Почва #${landId}` : "";

    const notes = [];
    const g = mapData.grail;
    if (
      g?.has_grail &&
      g.z === state.mapLayer &&
      Math.abs(g.x - x) <= hitRadius &&
      Math.abs(g.y - y) <= hitRadius
    ) {
      notes.push(`★ Грааль (${g.x}, ${g.y})`);
    }
    if (els.mapShowHeroes.checked) {
      const nearHero = findNearestMapEntity(state.heroes, x, y, hitRadius);
      if (nearHero) {
        notes.push(`Герой: ${nearHero.name} (${nearHero.x}, ${nearHero.y})`);
      }
    }
    if (els.mapShowTowns.checked) {
      const nearTown = findNearestMapEntity(mapData.towns || [], x, y, hitRadius);
      if (nearTown) {
        notes.push(`Город: ${nearTown.type_name} (${nearTown.owner_name})`);
      }
    }

    const base = landName ? `(${x}, ${y}) — ${landName}` : `(${x}, ${y})`;
    els.grailHoverInfo.textContent = notes.length ? `${base} · ${notes.join(" | ")}` : base;
  }

  function handleMapClick(clientX, clientY) {
    if (!els.mapShowHeroes.checked) return;
    const cell = mapCellFromEvent(clientX, clientY);
    if (!cell) return;
    const { x, y, hitRadius } = cell;
    const nearHero = findNearestMapEntity(state.heroes, x, y, hitRadius);
    if (nearHero && nearHero.index !== state.selectedHeroIndex) {
      disarmAllConfirmations();
      state.selectedHeroIndex = nearHero.index;
      clearHeroDirty();
      updateHeroListSelection();
      renderEditor();
      setStatus(`Выбран герой ${nearHero.name}.`, "info");
    }
  }

  /* ================================================================== */
  /* EDITOR RENDER & SYNC                                               */
  /* ================================================================== */
  function mapLayersEqual(prevLayers, nextLayers) {
    if (!prevLayers || !nextLayers || prevLayers.length !== nextLayers.length) return false;
    for (let i = 0; i < prevLayers.length; i++) {
      if (prevLayers[i] !== nextLayers[i]) return false;
    }
    return true;
  }

  function syncHeroFieldsPreservingDirty(hero) {
    if (!hero) return;
    updateHeroHeader(hero);

    if (!state.dirtySkills.has("attack")) skillInputs.attack.value = String(hero.attack);
    if (!state.dirtySkills.has("defense")) skillInputs.defense.value = String(hero.defense);
    if (!state.dirtySkills.has("spell_power")) skillInputs.spell_power.value = String(hero.spell_power);
    if (!state.dirtySkills.has("knowledge")) skillInputs.knowledge.value = String(hero.knowledge);

    if (!state.dirtyStats.has("experience")) els.statExp.value = String(hero.experience);
    if (!state.dirtyStats.has("level")) els.statLevel.value = String(hero.level);
    if (!state.dirtyStats.has("spell_points")) els.statMana.value = String(hero.spell_points);
    if (!state.dirtyStats.has("movement")) els.statMovement.value = String(hero.movement);
    if (!state.dirtyStats.has("morale_bonus")) els.statMorale.value = String(hero.morale_bonus ?? 0);
    if (!state.dirtyStats.has("luck_bonus")) els.statLuck.value = String(hero.luck_bonus ?? 0);

    if (state.activeTab === "army") {
      if (!state.dirtySlot) {
        selectSlot(state.selectedSlot, false);
      } else {
        renderSlots(hero);
      }
      state.staleTabs.delete("army");
    } else {
      state.staleTabs.add("army");
    }

    if (state.activeTab === "skills") {
      renderSecondarySkills(hero);
      state.staleTabs.delete("skills");
    } else {
      state.staleTabs.add("skills");
    }

    if (state.activeTab === "spells") {
      renderSpells(hero);
      state.staleTabs.delete("spells");
    } else {
      state.staleTabs.add("spells");
    }

    if (state.activeTab === "artifacts") {
      renderArtifacts(hero);
      state.staleTabs.delete("artifacts");
    } else {
      state.staleTabs.add("artifacts");
    }

    if (state.activeTab === "grail") {
      renderGrailMap();
    }
    updateDirtyIndicators();
  }

  function renderEditor() {
    if (!state.connected) {
      els.emptyState.hidden = false;
      els.heroContent.hidden = true;
      return;
    }

    const hero = currentHero();
    els.emptyState.hidden = true;
    els.heroContent.hidden = false;

    for (let i = 0; i < els.tabBtns.length; i++) {
      const btn = els.tabBtns[i];
      btn.disabled = !hero && HERO_TABS.has(btn.dataset.tab);
    }

    if (!hero) {
      disarmConfirmation("revert-hero");
      applyGamePortrait(els.heroHeaderPortrait, "heroes", null);
      els.heroName.textContent = "Нет активных героев";
      els.heroOwnerDot.style.backgroundColor = "#8e98ad";
      els.heroMetaText.textContent = "Доступны разделы «Ресурсы», «Замок» и «Грааль и карта»";
      els.revertBtn.disabled = true;
      updateTabBadges(null);
      updateTownTabBadge();
      if (HERO_TABS.has(state.activeTab)) {
        switchTab("grail", { triggerSync: false });
      }
      renderResources();
      if (state.activeTab === "grail") {
        renderGrailMap();
      } else if (state.activeTab === "town") {
        renderTownEditor();
      }
      return;
    }

    updateHeroHeader(hero);

    skillInputs.attack.value = String(hero.attack);
    skillInputs.defense.value = String(hero.defense);
    skillInputs.spell_power.value = String(hero.spell_power);
    skillInputs.knowledge.value = String(hero.knowledge);

    els.statExp.value = String(hero.experience);
    els.statLevel.value = String(hero.level);
    els.statMana.value = String(hero.spell_points);
    els.statMovement.value = String(hero.movement);
    els.statMorale.value = String(hero.morale_bonus ?? 0);
    els.statLuck.value = String(hero.luck_bonus ?? 0);

    if (state.activeTab === "army") {
      selectSlot(state.selectedSlot, false);
      state.staleTabs.delete("army");
    } else {
      state.staleTabs.add("army");
    }
    if (state.activeTab === "skills") {
      renderSecondarySkills(hero);
      state.staleTabs.delete("skills");
    } else {
      state.staleTabs.add("skills");
    }
    if (state.activeTab === "spells") {
      renderSpells(hero);
      state.staleTabs.delete("spells");
    } else {
      state.staleTabs.add("spells");
    }
    if (state.activeTab === "artifacts") {
      renderArtifacts(hero);
      state.staleTabs.delete("artifacts");
    } else {
      state.staleTabs.add("artifacts");
    }

    renderResources();
    updateTownTabBadge();
    if (state.activeTab === "town") {
      renderTownEditor();
    } else if (state.activeTab === "grail") {
      renderGrailMap();
    }
    updateDirtyIndicators();
  }

  function applyFullRefreshData(data, { silent = false } = {}) {
    state.lastSyncRev = null;
    state.hasDeferredInputSync = false;
    state.deferredSlotSync = false;
    state.deferredTownSync = false;
    disarmAllConfirmations();
    clearAllDirty();
    state.dirtyTownSlot = false;
    state.queuedResourceValues.clear();
    state.renderedResourcePlayersKey = "";
    state.lastSyncedResValues = null;
    state.lastHoveredCellKey = "";

    let catalogChanged = false;
    if (data.creatures) {
      state.creatures = data.creatures;
      catalogChanged = true;
    }
    if (data.secondary_skills) {
      state.secondarySkills = data.secondary_skills;
      catalogChanged = true;
    }
    if (data.spells) {
      state.spells = data.spells;
      catalogChanged = true;
    }
    if (data.artifacts) {
      state.artifacts = data.artifacts;
      catalogChanged = true;
    }
    if (data.resource_names) {
      state.resourceNames = data.resource_names;
    }
    if (data.town_buildings) {
      state.townBuildings = data.town_buildings;
      catalogChanged = true;
    }
    if (catalogChanged || state.catalogVersion === 0) {
      indexCatalogs();
    }

    setHeroes(data.heroes || []);
    setPlayers(data.players || []);
    setTowns(data.towns_detail || []);

    const nextMap = data.map || null;
    const nextLayers = nextMap?.layers || null;
    const sameMapLayers =
      nextMap &&
      state.map &&
      nextMap.map_size === state.map.map_size &&
      mapLayersEqual(state.lastMapLayers, nextLayers);
    state.map = nextMap;
    if (!sameMapLayers) {
      state.lastMapLayers = nextLayers;
      state.decodedLayers = decodeMapLayers(state.map);
      state.terrainCache = [];
    }
    state.activePlayer = data.active_player ?? -1;

    if (data.connected) {
      if (state.map?.grail?.has_grail && state.activeTab !== "grail") {
        state.mapLayer = state.map.grail.z === 1 ? 1 : 0;
      }
      setConnectionState(true, `Подключено · героев: ${state.heroes.length}`, "ok");
      if (!state.heroesByIndex.has(state.selectedHeroIndex)) {
        state.selectedHeroIndex = state.heroes[0]?.index ?? null;
      }
      if (!state.townsByIndex.has(state.selectedTownIndex)) {
        const firstActive = state.towns.find((t) => t.is_active_player);
        state.selectedTownIndex = firstActive?.index ?? state.towns[0]?.index ?? null;
      }
      if (state.heroes.length === 0) {
        setStatus("Подключено (активных героев нет — доступны Ресурсы, Замок и Грааль).", "warn");
      } else {
        setStatus(data.message || "Данные из памяти игры обновлены.", "ok");
      }
    } else {
      setConnectionState(false, "Нет подключения", data.level || "warn");
      state.selectedHeroIndex = null;
      state.selectedTownIndex = null;
      els.emptyTitle.textContent = "Подключитесь к запущенной игре";
      els.emptySubtitle.textContent = data.message || "Запустите HotA и загрузите партию.";
      setStatus(data.message || "Игра не найдена.", data.level || "warn");
    }

    renderHeroList();
    if (!data.connected && !silent) {
      renderCreaturePicker();
      renderTownCreaturePicker();
    }
    renderEditor();
  }

  function isEditingHeroSlot() {
    const hasFocus = typeof document.hasFocus === "function" ? document.hasFocus() : true;
    return (
      hasFocus &&
      (document.activeElement === els.slotCount ||
        document.activeElement === els.creatureSearch ||
        els.creaturePickerList.contains(document.activeElement))
    );
  }

  function isEditingTownInput() {
    const activeEl = document.activeElement;
    const hasFocus = typeof document.hasFocus === "function" ? document.hasFocus() : true;
    return Boolean(
      hasFocus &&
        activeEl &&
        (activeEl.classList?.contains("town-rec-input") ||
          activeEl === els.townSlotCount ||
          activeEl === els.townCreatureSearch ||
          activeEl === els.townHeroSearch ||
          els.townCreaturePickerList?.contains(activeEl))
    );
  }

  function flushDeferredLiveSync({ fromFocus = false } = {}) {
    if (state.hasDeferredInputSync) {
      state.hasDeferredInputSync = false;
      const hero = currentHero();
      if (hero) {
        syncInputValue(skillInputs.attack, hero.attack, hero.attack, state.dirtySkills, "attack", { fromFocus });
        syncInputValue(skillInputs.defense, hero.defense, hero.defense, state.dirtySkills, "defense", { fromFocus });
        syncInputValue(skillInputs.spell_power, hero.spell_power, hero.spell_power, state.dirtySkills, "spell_power", { fromFocus });
        syncInputValue(skillInputs.knowledge, hero.knowledge, hero.knowledge, state.dirtySkills, "knowledge", { fromFocus });
        syncInputValue(els.statExp, hero.experience, hero.experience, state.dirtyStats, "experience", { fromFocus });
        syncInputValue(els.statLevel, hero.level, hero.level, state.dirtyStats, "level", { fromFocus });
        syncInputValue(els.statMana, hero.spell_points, hero.spell_points, state.dirtyStats, "spell_points", { fromFocus });
        syncInputValue(els.statMovement, hero.movement, hero.movement, state.dirtyStats, "movement", { fromFocus });
        syncInputValue(els.statMorale, hero.morale_bonus ?? 0, hero.morale_bonus ?? 0, state.dirtyStats, "morale_bonus", { fromFocus });
        syncInputValue(els.statLuck, hero.luck_bonus ?? 0, hero.luck_bonus ?? 0, state.dirtyStats, "luck_bonus", { fromFocus });
      }
      renderResources({ liveSync: true, fromFocus });
      updateDirtyIndicators();
    }

    if (state.deferredSlotSync) {
      const hero = currentHero();
      if (!hero || state.dirtySlot) {
        state.deferredSlotSync = false;
      } else if (state.activeTab === "army") {
        if (fromFocus || !isEditingHeroSlot()) {
          state.deferredSlotSync = false;
          selectSlot(state.selectedSlot, false);
        }
      } else {
        state.deferredSlotSync = false;
        state.staleTabs.add("army");
      }
    }

    if (state.deferredTownSync) {
      if (state.dirtyTownSlot || state.activeTab !== "town") {
        state.deferredTownSync = false;
      } else if (!isEditingTownInput()) {
        state.deferredTownSync = false;
        renderTownEditor();
      }
    }
  }

  function maybeSyncTownEditor(prevTowns, heroesChanged = false) {
    updateTownTabBadge();
    if (state.activeTab !== "town") {
      state.deferredTownSync = false;
      return;
    }
    const editingTownInput = isEditingTownInput();
    const changed =
      !townsEqual(prevTowns, state.towns) ||
      (state.townSubTab === "heroes" && heroesChanged) ||
      state.deferredTownSync;
    if (!changed) return;
    if (!editingTownInput && !state.dirtyTownSlot) {
      state.deferredTownSync = false;
      renderTownEditor();
    } else if (editingTownInput && !state.dirtyTownSlot) {
      state.deferredTownSync = true;
    }
  }

  function heroTransferSig(heroes) {
    if (!Array.isArray(heroes) || heroes.length === 0) return "";
    const parts = [];
    for (let i = 0; i < heroes.length; i++) {
      const h = heroes[i];
      parts.push(`${h.index}:${h.name}:${h.level}:${h.owner}:${h.backpack?.length ?? 0}`);
    }
    return parts.join("|");
  }

  function applyLiveSyncData(data, { fromFocus = false } = {}) {
    const prevHeroesKey = heroesListKey(state.heroes);
    const prevTransferSig = heroTransferSig(state.heroes);
    const prevSelectedHero = currentHero();
    const prevSelectedIndex = state.selectedHeroIndex;
    const isGrailActive = state.activeTab === "grail";
    const prevMapSig = isGrailActive ? mapDynamicSig(state.map, state.heroes, prevSelectedIndex) : "";
    const prevTowns = state.towns;

    setHeroes(data.heroes || []);
    setPlayers(data.players || []);
    if (Array.isArray(data.towns_detail)) {
      setTowns(data.towns_detail);
    }
    state.activePlayer = data.active_player ?? -1;

    if (state.map) {
      if (data.grail !== undefined && data.grail !== null) {
        state.map.grail = data.grail;
      }
      if (Array.isArray(data.towns)) {
        state.map.towns = data.towns;
      }
    }

    setConnectionState(true, `Подключено · героев: ${state.heroes.length}`, "ok");

    const heroExisted = state.heroesByIndex.has(state.selectedHeroIndex);
    if (!heroExisted) {
      state.selectedHeroIndex = state.heroes[0]?.index ?? null;
      clearHeroDirty();
    }

    const newHeroesKey = heroesListKey(state.heroes);
    const heroesChanged = newHeroesKey !== prevHeroesKey;
    const transferSigChanged = heroTransferSig(state.heroes) !== prevTransferSig;
    if (heroesChanged || state.selectedHeroIndex !== prevSelectedIndex) {
      renderHeroList();
    }

    const hero = currentHero();
    for (let i = 0; i < els.tabBtns.length; i++) {
      const btn = els.tabBtns[i];
      btn.disabled = !hero && HERO_TABS.has(btn.dataset.tab);
    }

    if (!hero) {
      if (prevSelectedHero) {
        renderEditor();
      } else {
        renderResources({ liveSync: true, fromFocus });
        maybeSyncTownEditor(prevTowns, heroesChanged);
        if (isGrailActive) {
          const newMapSig = mapDynamicSig(state.map, state.heroes, state.selectedHeroIndex);
          if (newMapSig !== prevMapSig) {
            state.lastHoveredCellKey = "";
            renderGrailMap();
          }
        }
      }
      return;
    }

    if (!prevSelectedHero || prevSelectedHero.index !== hero.index) {
      state.hasDeferredInputSync = false;
      state.deferredSlotSync = false;
      disarmAllConfirmations();
      clearHeroDirty();
      renderEditor();
      return;
    }

    state.hasDeferredInputSync = false;
    updateHeroHeader(hero);

    syncInputValue(skillInputs.attack, hero.attack, prevSelectedHero.attack, state.dirtySkills, "attack", { fromFocus });
    syncInputValue(skillInputs.defense, hero.defense, prevSelectedHero.defense, state.dirtySkills, "defense", { fromFocus });
    syncInputValue(skillInputs.spell_power, hero.spell_power, prevSelectedHero.spell_power, state.dirtySkills, "spell_power", { fromFocus });
    syncInputValue(skillInputs.knowledge, hero.knowledge, prevSelectedHero.knowledge, state.dirtySkills, "knowledge", { fromFocus });

    const expOrLvlServerChanged =
      prevSelectedHero.experience !== hero.experience || prevSelectedHero.level !== hero.level;
    if (fromFocus && expOrLvlServerChanged) {
      els.statExp.value = String(hero.experience);
      els.statLevel.value = String(hero.level);
      state.dirtyStats.delete("experience");
      state.dirtyStats.delete("level");
    } else {
      syncInputValue(els.statExp, hero.experience, prevSelectedHero.experience, state.dirtyStats, "experience", { fromFocus });
      syncInputValue(els.statLevel, hero.level, prevSelectedHero.level, state.dirtyStats, "level", { fromFocus });
    }
    if (!state.dirtyStats.has("experience") && !state.dirtyStats.has("level")) {
      state.lastEditedExpOrLevel = null;
      state.lastTouchedExpOrLevel = null;
    }
    syncInputValue(els.statMana, hero.spell_points, prevSelectedHero.spell_points, state.dirtyStats, "spell_points", { fromFocus });
    syncInputValue(els.statMovement, hero.movement, prevSelectedHero.movement, state.dirtyStats, "movement", { fromFocus });
    syncInputValue(els.statMorale, hero.morale_bonus ?? 0, prevSelectedHero.morale_bonus ?? 0, state.dirtyStats, "morale_bonus", { fromFocus });
    syncInputValue(els.statLuck, hero.luck_bonus ?? 0, prevSelectedHero.luck_bonus ?? 0, state.dirtyStats, "luck_bonus", { fromFocus });
    updateDirtyIndicators();

    if (!armyEqual(prevSelectedHero.army, hero.army) || state.deferredSlotSync) {
      if (state.activeTab === "army") {
        renderSlots(hero);
        const prevSlot = prevSelectedHero.army[state.selectedSlot];
        const nextSlot = hero.army[state.selectedSlot];
        const slotChanged = !armySlotEqual(prevSlot, nextSlot) || state.deferredSlotSync;
        const editingSlot = isEditingHeroSlot();
        if (slotChanged) {
          if (fromFocus || (!state.dirtySlot && !editingSlot)) {
            state.deferredSlotSync = false;
            selectSlot(state.selectedSlot, false);
          } else if (!state.dirtySlot && editingSlot) {
            state.deferredSlotSync = true;
          } else {
            state.deferredSlotSync = false;
          }
        }
      } else {
        state.deferredSlotSync = false;
        state.staleTabs.add("army");
      }
    }

    if (!secSkillsEqual(prevSelectedHero.sec_skills, hero.sec_skills)) {
      if (state.activeTab === "skills") {
        renderSecondarySkills(hero);
      } else {
        state.staleTabs.add("skills");
      }
    }

    const learnedSpellsOrBookChanged =
      prevSelectedHero.has_spellbook !== hero.has_spellbook ||
      !numArrayEqual(prevSelectedHero.learned_spells, hero.learned_spells);
    const availableSpellsChanged = !numArrayEqual(
      prevSelectedHero.available_spells,
      hero.available_spells
    );
    if (learnedSpellsOrBookChanged || availableSpellsChanged) {
      if (state.activeTab === "spells") {
        renderSpells(hero);
      } else {
        state.staleTabs.add("spells");
      }
    }

    const artifactsChanged =
      !bodyArtifactsEqual(prevSelectedHero.body_artifacts, hero.body_artifacts) ||
      !backpackEqual(prevSelectedHero.backpack, hero.backpack) ||
      Boolean(prevSelectedHero.has_locked_slots) !== Boolean(hero.has_locked_slots);
    if (artifactsChanged) {
      if (state.activeTab === "artifacts") {
        renderArtifacts(hero);
      } else {
        state.staleTabs.add("artifacts");
      }
    } else if (heroesChanged || transferSigChanged) {
      if (state.activeTab === "artifacts") {
        updateArtTransferDependentUI(hero);
      } else {
        state.staleTabs.add("artifacts");
      }
    } else if (learnedSpellsOrBookChanged) {
      if (state.activeTab === "artifacts") {
        updateTransferDupsBpBtn(hero);
      } else {
        state.staleTabs.add("artifacts");
      }
    }

    renderResources({ liveSync: true, fromFocus });
    maybeSyncTownEditor(prevTowns, heroesChanged);

    if (isGrailActive) {
      const newMapSig = mapDynamicSig(state.map, state.heroes, state.selectedHeroIndex);
      if (newMapSig !== prevMapSig) {
        state.lastHoveredCellKey = "";
        renderGrailMap();
      }
    }
  }

  function beginMutation() {
    state.inFlightMutations++;
    state.mutationEpoch++;
    state.lastSyncRev = null;
  }

  function endMutation() {
    state.mutationEpoch++;
    state.inFlightMutations = Math.max(0, state.inFlightMutations - 1);
    if (state.inFlightMutations === 0 && !state.isRefreshing && (state.pendingManualRefresh || state.pendingFocusSync)) {
      queueMicrotask(() => {
        if (state.inFlightMutations === 0 && !state.isRefreshing) {
          drainPendingSync();
        }
      });
    }
  }

  function enqueueHeroMutation(heroIndex, task) {
    const prev = state.heroWriteChains.get(heroIndex) || Promise.resolve();
    const next = prev.then(task, task);
    const tail = next.catch(() => {});
    state.heroWriteChains.set(heroIndex, tail);
    tail.finally(() => {
      if (state.heroWriteChains.get(heroIndex) === tail) {
        state.heroWriteChains.delete(heroIndex);
      }
    });
    return next;
  }

  function enqueueDualHeroMutation(idxA, idxB, task) {
    const lo = Math.min(idxA, idxB);
    const hi = Math.max(idxA, idxB);
    if (lo === hi) return enqueueHeroMutation(lo, task);
    const prevLo = state.heroWriteChains.get(lo) || Promise.resolve();
    const prevHi = state.heroWriteChains.get(hi) || Promise.resolve();
    const next = Promise.all([prevLo, prevHi]).then(task, task);
    const tail = next.catch(() => {});
    state.heroWriteChains.set(lo, tail);
    state.heroWriteChains.set(hi, tail);
    tail.finally(() => {
      if (state.heroWriteChains.get(lo) === tail) {
        state.heroWriteChains.delete(lo);
      }
      if (state.heroWriteChains.get(hi) === tail) {
        state.heroWriteChains.delete(hi);
      }
    });
    return next;
  }

  async function drainPendingSync() {
    if (state.pendingManualRefresh) {
      state.pendingManualRefresh = false;
      state.pendingFocusSync = false;
      await refreshAll();
    } else if (state.pendingFocusSync && state.inFlightMutations === 0) {
      state.pendingFocusSync = false;
      await syncState({ fromFocus: true });
    }
  }

  function handleConnectionError(err) {
    state.lastSyncRev = null;
    state.hasDeferredInputSync = false;
    state.deferredSlotSync = false;
    state.deferredTownSync = false;
    disarmAllConfirmations();
    cancelGrailPing();
    setConnectionState(false, "Ошибка связи", "err");
    setHeroes([]);
    setPlayers([]);
    setTowns([]);
    state.map = null;
    state.lastMapLayers = null;
    state.decodedLayers = [];
    state.terrainCache = [];
    state.lastHoveredCellKey = "";
    state.selectedHeroIndex = null;
    state.selectedTownIndex = null;
    state.dirtyTownSlot = false;
    state.staleTabs.clear();
    state.queuedResourceValues.clear();
    state.renderedResourcePlayersKey = "";
    state.resourceCardEls = [];
    state.resourceInputEls = [];
    state.lastSyncedResValues = null;
    clearAllDirty();
    updateTownTabBadge();
    els.emptyTitle.textContent = "Нет связи с сервером редактора";
    els.emptySubtitle.textContent = "Локальный сервер не отвечает. Перезапустите «Запуск.pyw».";
    renderHeroList();
    renderEditor();
    setStatus(`Ошибка обновления: ${err.message}`, "err");
  }

  async function syncState({ fromFocus = false } = {}) {
    if (state.inFlightMutations > 0) {
      if (fromFocus) {
        state.pendingFocusSync = true;
      }
      return;
    }
    if (state.isRefreshing) {
      if (fromFocus && !state.isFocusSyncInFlight) {
        state.pendingFocusSync = true;
      }
      return;
    }
    state.isRefreshing = true;
    state.isFocusSyncInFlight = fromFocus;
    const epochAtStart = state.mutationEpoch;
    try {
      const syncOpts = state.lastSyncRev
        ? { method: "POST", body: JSON.stringify({ since_rev: state.lastSyncRev }) }
        : { method: "POST" };
      const data = await api("/api/sync", syncOpts);
      if (state.inFlightMutations > 0 || state.mutationEpoch !== epochAtStart) {
        return;
      }
      if (data.unchanged) {
        if (data.rev) state.lastSyncRev = data.rev;
        flushDeferredLiveSync({ fromFocus });
        return;
      }
      if (!data.connected || data.full_refresh) {
        applyFullRefreshData(data, { silent: true });
      } else {
        state.lastSyncRev = data.rev || null;
        applyLiveSyncData(data, { fromFocus });
      }
    } catch (err) {
      handleConnectionError(err);
    } finally {
      state.isRefreshing = false;
      state.isFocusSyncInFlight = false;
      await drainPendingSync();
    }
  }

  async function refreshAll({ silent = false, startup = false } = {}) {
    if (state.isRefreshing) {
      if (!silent) state.pendingManualRefresh = true;
      return;
    }
    state.isRefreshing = true;
    if (!silent) {
      els.refreshBtn.disabled = true;
      els.emptyRefreshBtn.disabled = true;
      els.refreshBtnLabel.textContent = "Обновление…";
      els.emptyRefreshBtn.textContent = "Подключение…";
    }
    try {
      const reqOpts = startup
        ? { method: "POST", body: JSON.stringify({ startup: true }) }
        : { method: "POST" };
      const data = await api("/api/refresh", reqOpts);
      applyFullRefreshData(data, { silent });
    } catch (err) {
      handleConnectionError(err);
    } finally {
      state.isRefreshing = false;
      if (!silent) {
        els.refreshBtn.disabled = false;
        els.emptyRefreshBtn.disabled = false;
        els.refreshBtnLabel.textContent = "Обновить";
        els.emptyRefreshBtn.textContent = "Подключить";
      }
      await drainPendingSync();
    }
  }

  /* ================================================================== */
  /* MUTATIONS                                                          */
  /* ================================================================== */
  function applySkills({ silent = false } = {}) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    const sentRaw = {
      attack: skillInputs.attack.value.trim(),
      defense: skillInputs.defense.value.trim(),
      spell_power: skillInputs.spell_power.value.trim(),
      knowledge: skillInputs.knowledge.value.trim(),
    };
    const sent = {
      attack: clampInt(sentRaw.attack, hero.attack, 0, 127),
      defense: clampInt(sentRaw.defense, hero.defense, 0, 127),
      spell_power: clampInt(sentRaw.spell_power, hero.spell_power, 0, 127),
      knowledge: clampInt(sentRaw.knowledge, hero.knowledge, 0, 127),
    };
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/skills", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            ...sent,
          }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          const updatedHero = res.hero || currentHero();
          for (const [key, input] of Object.entries(skillInputs)) {
            const curRaw = input.value.trim();
            if (curRaw === sentRaw[key] || curRaw === String(sent[key])) {
              state.dirtySkills.delete(key);
            } else if (!updatedHero || curRaw !== String(updatedHero[key])) {
              state.dirtySkills.add(key);
            }
          }
          syncHeroFieldsPreservingDirty(currentHero());
        }
        if (!silent) setStatus("Основные навыки обновлены.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка записи навыков: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function applyHeroStats({ silent = false } = {}) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;

    let experience = hero.experience;
    let level = hero.level;
    let syncMode = "none";

    if (state.lastEditedExpOrLevel === "level") {
      level = clampInt(els.statLevel.value, hero.level, 1, MAX_XP_LEVEL);
      experience = xpForLevel(level);
      syncMode = "from_level";
    } else if (state.lastEditedExpOrLevel === "experience") {
      experience = clampInt(els.statExp.value, hero.experience, 0, MAX_EXPERIENCE);
      level = levelForXp(experience);
      syncMode = "from_experience";
    }

    els.statExp.value = String(experience);
    els.statLevel.value = String(level);

    const statInputMap = {
      experience: els.statExp,
      level: els.statLevel,
      spell_points: els.statMana,
      movement: els.statMovement,
      morale_bonus: els.statMorale,
      luck_bonus: els.statLuck,
    };
    const sentRaw = {
      experience: els.statExp.value.trim(),
      level: els.statLevel.value.trim(),
      spell_points: els.statMana.value.trim(),
      movement: els.statMovement.value.trim(),
      morale_bonus: els.statMorale.value.trim(),
      luck_bonus: els.statLuck.value.trim(),
    };
    const sent = {
      experience,
      level,
      spell_points: clampInt(sentRaw.spell_points, hero.spell_points, 0, 30000),
      movement: clampInt(sentRaw.movement, hero.movement, 0, 999999),
      morale_bonus: clampInt(sentRaw.morale_bonus, hero.morale_bonus ?? 0, -127, 127),
      luck_bonus: clampInt(sentRaw.luck_bonus, hero.luck_bonus ?? 0, -127, 127),
    };

    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/hero_stats", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            ...sent,
            sync_mode: syncMode,
          }),
        });
        updateHeroInState(res.hero);
        renderHeroList();
        if (state.selectedHeroIndex === targetHeroIndex) {
          const updatedHero = res.hero || currentHero();
          for (const [key, input] of Object.entries(statInputMap)) {
            const curRaw = input.value.trim();
            if (curRaw === sentRaw[key] || curRaw === String(sent[key])) {
              state.dirtyStats.delete(key);
            } else if (!updatedHero || curRaw !== String(updatedHero[key] ?? 0)) {
              state.dirtyStats.add(key);
            }
          }
          if (!state.dirtyStats.has("experience") && !state.dirtyStats.has("level")) {
            state.lastEditedExpOrLevel = null;
            state.lastTouchedExpOrLevel = null;
          } else if (!state.lastEditedExpOrLevel) {
            state.lastEditedExpOrLevel =
              state.lastTouchedExpOrLevel || (state.dirtyStats.has("level") ? "level" : "experience");
          }
          syncHeroFieldsPreservingDirty(currentHero());
        }
        if (!silent) setStatus("Параметры героя обновлены.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка записи параметров: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  async function applyAllHeroChanges() {
    const hero = currentHero();
    if (!hero) return;
    const targetHeroIndex = hero.index;
    const hasDirtySkills = state.dirtySkills.size > 0;
    const hasDirtyStats = state.dirtyStats.size > 0;

    if (!hasDirtySkills && !hasDirtyStats) {
      const ok1 = await applySkills({ silent: true });
      if (!ok1 || state.selectedHeroIndex !== targetHeroIndex) {
        if (ok1) setStatus("Основные навыки обновлены.", "ok");
        return;
      }
      const ok2 = await applyHeroStats({ silent: true });
      if (ok2) setStatus("Характеристики героя применены.", "ok");
      return;
    }

    if (hasDirtySkills && hasDirtyStats) {
      const ok1 = await applySkills({ silent: true });
      if (!ok1 || state.selectedHeroIndex !== targetHeroIndex) {
        if (ok1) setStatus("Основные навыки обновлены.", "ok");
        return;
      }
      const ok2 = await applyHeroStats({ silent: true });
      if (ok2) setStatus("Навыки и параметры героя обновлены.", "ok");
    } else if (hasDirtySkills) {
      await applySkills();
    } else {
      await applyHeroStats();
    }
  }

  function quickApplySingleStat(field, value, label) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    const statInputByField = {
      experience: els.statExp,
      level: els.statLevel,
      spell_points: els.statMana,
      movement: els.statMovement,
      morale_bonus: els.statMorale,
      luck_bonus: els.statLuck,
    };
    const input = statInputByField[field] || null;
    const targetStr = String(value);
    if (input) {
      input.value = targetStr;
    }
    state.dirtyStats.delete(field);
    updateDirtyIndicators();

    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/hero_stats", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            sync_mode: "none",
            [field]: value,
          }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          const updatedHero = res.hero || currentHero();
          const curRaw = input ? input.value.trim() : null;
          if (curRaw === null || curRaw === targetStr) {
            state.dirtyStats.delete(field);
          } else if (!updatedHero || curRaw !== String(updatedHero[field] ?? 0)) {
            state.dirtyStats.add(field);
          }
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(label, "ok");
        return true;
      } catch (err) {
        if (state.selectedHeroIndex === targetHeroIndex) {
          const curHero = currentHero();
          const curRaw = input ? input.value.trim() : null;
          if (curHero && input && curRaw === targetStr && !state.dirtyStats.has(field)) {
            input.value = String(curHero[field] ?? 0);
          }
          updateDirtyIndicators();
        }
        setStatus(`Ошибка записи параметра: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function discardHeroStatsDraft() {
    const hero = currentHero();
    if (!hero) return;
    state.dirtySkills.clear();
    state.dirtyStats.clear();
    state.lastEditedExpOrLevel = null;
    state.lastTouchedExpOrLevel = null;
    syncHeroFieldsPreservingDirty(hero);
    setStatus("Несохранённые правки характеристик сброшены.", "info");
  }

  async function applySlot() {
    const hero = currentHero();
    if (!hero) return false;
    const targetHeroIndex = hero.index;
    const targetSlot = state.selectedSlot;

    const count = clampInt(els.slotCount.value, 0, 0, 999999);
    els.slotCount.value = String(count);

    if (count === 0) {
      return clearSlot(targetSlot);
    }

    const sentCreatureId = state.selectedCreatureId;
    if (sentCreatureId === null || Number.isNaN(sentCreatureId)) {
      setStatus("Выберите существо из списка.", "warn");
      return false;
    }

    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/slot", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            slot: targetSlot,
            creature_id: sentCreatureId,
            count,
          }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          if (state.selectedSlot === targetSlot) {
            const unchanged =
              state.selectedCreatureId === sentCreatureId &&
              els.slotCount.value.trim() === String(count);
            state.dirtySlot = !unchanged;
            syncHeroFieldsPreservingDirty(currentHero());
          } else {
            const cur = currentHero();
            if (cur) {
              updateHeroHeader(cur);
              renderSlots(cur);
              updateDirtyIndicators();
            }
          }
        }
        setStatus(res.message || `Слот ${targetSlot + 1} обновлён.`, "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка изменения слота: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function clearSlot(slotIdx = state.selectedSlot) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    const wasSelectedSlot = state.selectedSlot === slotIdx;
    const creatureBefore = wasSelectedSlot ? state.selectedCreatureId : null;
    const countBefore = wasSelectedSlot ? els.slotCount.value.trim() : null;

    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/slot", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            slot: slotIdx,
            creature_id: -1,
            count: 0,
          }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          if (state.selectedSlot === slotIdx) {
            const userEditedMidFlight =
              wasSelectedSlot &&
              (state.selectedCreatureId !== creatureBefore || els.slotCount.value.trim() !== countBefore);
            state.dirtySlot = userEditedMidFlight;
            syncHeroFieldsPreservingDirty(currentHero());
          } else {
            const cur = currentHero();
            if (cur) {
              updateHeroHeader(cur);
              renderSlots(cur);
              updateDirtyIndicators();
            }
          }
        }
        setStatus(`Слот ${slotIdx + 1} очищен.`, "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка очистки слота: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function updateSecondarySkill(skillId, level) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/sec_skill", {
          method: "POST",
          body: JSON.stringify({ hero_index: targetHeroIndex, skill_id: skillId, level }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(res.message || "Навык обновлён.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка навыка: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function toggleSpell(spellId, enabled) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/spells", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            action: "toggle",
            spell_id: spellId,
            enabled,
          }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(res.message || "Книга заклинаний обновлена.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка заклинания: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function runSpellAction(action, extra = {}) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/spells", {
          method: "POST",
          body: JSON.stringify({ hero_index: targetHeroIndex, action, ...extra }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(res.message || "Книга заклинаний обновлена.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка книги заклинаний: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  async function runSpellBatch(action, spellIds = null) {
    if (state.isSpellBatchPending) {
      return false;
    }
    const isIdBatch = action === "batch_add" || action === "batch_remove";
    if (isIdBatch && (!Array.isArray(spellIds) || spellIds.length === 0)) {
      return false;
    }
    state.isSpellBatchPending = true;
    const heroBefore = currentHero();
    if (heroBefore && state.activeTab === "spells") {
      renderSpells(heroBefore);
    }
    try {
      const extra = isIdBatch ? { spell_ids: spellIds } : {};
      return await runSpellAction(action, extra);
    } finally {
      state.isSpellBatchPending = false;
      const heroAfter = currentHero();
      if (heroAfter && state.activeTab === "spells") {
        renderSpells(heroAfter);
      }
    }
  }

  function equipArtifact(artifactId) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    const targetBodySlot = state.selectedBodySlot;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/artifact/equip", {
          method: "POST",
          body: JSON.stringify({
            hero_index: targetHeroIndex,
            slot: targetBodySlot,
            artifact_id: artifactId,
          }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(res.message || "Артефакт обновлён.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка экипировки: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function addBackpackArtifact(artifactId) {
    const hero = currentHero();
    if (!hero || Number.isNaN(artifactId)) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/artifact/backpack/add", {
          method: "POST",
          body: JSON.stringify({ hero_index: targetHeroIndex, artifact_id: artifactId }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(res.message || "Артефакт добавлен в рюкзак.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка рюкзака: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function removeBackpackArtifact(bpIndex) {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/artifact/backpack/remove", {
          method: "POST",
          body: JSON.stringify({ hero_index: targetHeroIndex, bp_index: bpIndex }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          syncHeroFieldsPreservingDirty(currentHero());
        }
        setStatus(res.message || "Артефакт убран из рюкзака.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка рюкзака: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function transferArtifact({
    fromHeroIndex,
    toHeroIndex,
    sourceType,
    sourceIndex,
    targetMode = state.artTransferMode,
    expectedArtifactId,
    expectedSubtype,
  }) {
    if (fromHeroIndex === null || toHeroIndex === null || fromHeroIndex === toHeroIndex) {
      return Promise.resolve(false);
    }
    return enqueueDualHeroMutation(fromHeroIndex, toHeroIndex, async () => {
      beginMutation();
      state.isArtTransferPending = true;
      const curBefore = currentHero();
      if (curBefore && state.activeTab === "artifacts") {
        updateArtTransferDependentUI(curBefore);
      }
      try {
        const payload = {
          from_hero_index: fromHeroIndex,
          to_hero_index: toHeroIndex,
          source_type: sourceType,
          source_index: sourceIndex,
          target_mode: targetMode,
        };
        if (expectedArtifactId !== undefined && expectedArtifactId !== null) {
          payload.expected_artifact_id = expectedArtifactId;
        }
        if (typeof expectedSubtype === "number") {
          payload.expected_subtype = expectedSubtype;
        }
        const res = await api("/api/artifact/transfer", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        updateHeroInState(res.from_hero);
        updateHeroInState(res.to_hero);
        if (
          state.selectedHeroIndex === fromHeroIndex ||
          state.selectedHeroIndex === toHeroIndex
        ) {
          syncHeroFieldsPreservingDirty(currentHero());
        } else if (state.activeTab === "artifacts") {
          updateArtTransferDependentUI(currentHero());
        }
        setStatus(res.message || "Артефакт передан.", "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка передачи: ${err.message}`, "err");
        return false;
      } finally {
        state.isArtTransferPending = false;
        endMutation();
        const curAfter = currentHero();
        if (curAfter && state.activeTab === "artifacts") {
          updateArtTransferDependentUI(curAfter);
        }
      }
    });
  }

  function syncResourcesPreservingDirty() {
    const activePl = state.playersByOwner.get(state.selectedResourceOwner);
    if (!activePl) return;
    for (let i = 0; i < 7; i++) {
      const qKey = `${activePl.owner}:${i}`;
      if (state.dirtyResources.has(i) || state.queuedResourceValues.has(qKey)) continue;
      const input = state.resourceInputEls[i] || document.getElementById(`res-input-${i}`);
      if (input) input.value = String(activePl.resources[i] ?? 0);
    }
    state.lastSyncedResValues = activePl.resources.slice(0, 7);
    updateDirtyIndicators();
  }

  function clearQueuedResourcesForOwner(owner) {
    for (let i = 0; i < 7; i++) {
      state.queuedResourceValues.delete(`${owner}:${i}`);
    }
  }

  function quickIncrementResource(resIdx, delta, label) {
    const owner = state.selectedResourceOwner;
    if (owner === null) return;
    const pl = state.playersByOwner.get(owner);
    if (!pl) return;
    const input = state.resourceInputEls[resIdx] || document.getElementById(`res-input-${resIdx}`);
    const qKey = `${owner}:${resIdx}`;

    let base;
    if (state.queuedResourceValues.has(qKey)) {
      base = state.queuedResourceValues.get(qKey);
    } else if (state.dirtyResources.has(resIdx) && input) {
      base = clampInt(input.value, pl.resources[resIdx] ?? 0, 0, 999999999);
    } else {
      base = pl.resources[resIdx] ?? 0;
    }

    const nextVal = Math.min(999999999, Math.max(0, base + delta));
    state.queuedResourceValues.set(qKey, nextVal);
    if (input) input.value = String(nextVal);
    state.dirtyResources.delete(resIdx);
    updateDirtyIndicators();

    state.resourceWriteChain = state.resourceWriteChain.then(async () => {
      const targetVal = state.queuedResourceValues.get(qKey);
      if (targetVal === undefined) return;
      const latestPl = state.playersByOwner.get(owner);
      if (!latestPl) {
        state.queuedResourceValues.delete(qKey);
        return;
      }
      const values = latestPl.resources.slice(0, 7);
      while (values.length < 7) values.push(0);
      values[resIdx] = targetVal;

      beginMutation();
      try {
        const res = await api("/api/resources", {
          method: "POST",
          body: JSON.stringify({ owner, resources: values }),
        });
        if (res.player) {
          upsertPlayer(res.player);
        }
        const stillSameQueue = state.queuedResourceValues.get(qKey) === targetVal;
        if (stillSameQueue) {
          state.queuedResourceValues.delete(qKey);
        }
        if (state.selectedResourceOwner === owner) {
          const curInp = state.resourceInputEls[resIdx] || document.getElementById(`res-input-${resIdx}`);
          const updatedPl = res.player || state.playersByOwner.get(owner);
          if (stillSameQueue && curInp) {
            const curRaw = curInp.value.trim();
            if (curRaw !== String(targetVal) && (!updatedPl || curRaw !== String(updatedPl.resources[resIdx] ?? 0))) {
              state.dirtyResources.add(resIdx);
            }
          }
          syncResourcesPreservingDirty();
        }
        setStatus(`${label} применено.`, "ok");
      } catch (err) {
        if (state.queuedResourceValues.get(qKey) === targetVal) {
          state.queuedResourceValues.delete(qKey);
        }
        if (state.selectedResourceOwner === owner) {
          syncResourcesPreservingDirty();
        }
        setStatus(`Ошибка записи ресурсов: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function applyResources(customMessage = "") {
    const owner = state.selectedResourceOwner;
    if (owner === null) return Promise.resolve();
    const inputs = state.resourceInputEls.length === 7
      ? state.resourceInputEls
      : Array.from(els.resourcesGrid.querySelectorAll("input[data-res-index]")).sort(
          (a, b) => Number(a.dataset.resIndex) - Number(b.dataset.resIndex)
        );
    if (inputs.length !== 7) return Promise.resolve();
    const curPl = state.playersByOwner.get(owner);
    const rawValues = inputs.map((inp) => inp.value.trim());
    const values = inputs.map((inp, idx) =>
      clampInt(rawValues[idx], curPl ? (curPl.resources[idx] ?? 0) : 0, 0, 999999999)
    );

    clearQueuedResourcesForOwner(owner);
    state.resourceWriteChain = state.resourceWriteChain.then(async () => {
      beginMutation();
      try {
        const res = await api("/api/resources", {
          method: "POST",
          body: JSON.stringify({ owner, resources: values }),
        });
        if (res.player) {
          upsertPlayer(res.player);
        }
        if (state.selectedResourceOwner === owner) {
          const updatedPl = res.player || state.playersByOwner.get(owner);
          for (let i = 0; i < 7; i++) {
            const inp = state.resourceInputEls[i] || document.getElementById(`res-input-${i}`);
            const curRaw = inp ? inp.value.trim() : null;
            if (curRaw === null || curRaw === rawValues[i] || curRaw === String(values[i])) {
              state.dirtyResources.delete(i);
            } else if (!updatedPl || curRaw !== String(updatedPl.resources[i] ?? 0)) {
              state.dirtyResources.add(i);
            }
          }
          syncResourcesPreservingDirty();
        }
        setStatus(customMessage ? `${customMessage} применено.` : res.message || "Ресурсы обновлены.", "ok");
      } catch (err) {
        setStatus(`Ошибка записи ресурсов: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
    return state.resourceWriteChain;
  }

  function discardResourcesDraft() {
    state.dirtyResources.clear();
    renderResources();
    setStatus("Несохранённые правки ресурсов сброшены.", "info");
  }

  function revertResources() {
    const owner = state.selectedResourceOwner;
    if (owner === null) return Promise.resolve();
    clearQueuedResourcesForOwner(owner);
    state.resourceWriteChain = state.resourceWriteChain.then(async () => {
      beginMutation();
      try {
        const res = await api("/api/resources/revert", {
          method: "POST",
          body: JSON.stringify({ owner }),
        });
        if (res.player) {
          upsertPlayer(res.player);
        }
        if (state.selectedResourceOwner === owner) {
          state.dirtyResources.clear();
          renderResources();
        }
        setStatus(res.message || "Ресурсы игрока откачены.", "ok");
      } catch (err) {
        setStatus(`Ошибка отката ресурсов: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
    return state.resourceWriteChain;
  }

  function revertHero() {
    const hero = currentHero();
    if (!hero) return Promise.resolve(false);
    const targetHeroIndex = hero.index;
    const targetHeroName = hero.name;
    return enqueueHeroMutation(targetHeroIndex, async () => {
      beginMutation();
      try {
        const res = await api("/api/revert", {
          method: "POST",
          body: JSON.stringify({ hero_index: targetHeroIndex }),
        });
        updateHeroInState(res.hero);
        if (state.selectedHeroIndex === targetHeroIndex) {
          clearHeroDirty();
          renderHeroList();
          renderEditor();
        } else {
          renderHeroList();
        }
        setStatus(`Герой ${targetHeroName} откачен к начальному снимку сессии.`, "ok");
        return true;
      } catch (err) {
        setStatus(`Ошибка отката: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  /* ================================================================== */
  /* EVENT WIRING                                                       */
  /* ================================================================== */
  els.tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  els.heroOwnerFilterBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.ownerFilter = btn.dataset.ownerFilter || "all";
      els.heroOwnerFilterBtns.forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
      renderHeroList();
    });
  });

  // Delegated click handler for hero sidebar items
  els.heroList.addEventListener("click", (e) => {
    const btn = e.target.closest(".hero-item[data-hero-index]");
    if (!btn) return;
    const heroIndex = Number(btn.dataset.heroIndex);
    if (Number.isNaN(heroIndex) || state.selectedHeroIndex === heroIndex) return;
    disarmAllConfirmations();
    state.selectedHeroIndex = heroIndex;
    clearHeroDirty();
    updateHeroListSelection();
    renderEditor();
    if (state.connected) {
      syncState({ fromFocus: false });
    }
  });

  function computeHeroSlotDirty() {
    const hero = currentHero();
    const slot = hero ? hero.army[state.selectedSlot] : null;
    if (!slot) return false;
    const isEmpty = slot.id < 0 || slot.count <= 0;
    if (isEmpty) return true;
    return state.selectedCreatureId !== slot.id || els.slotCount.value.trim() !== String(slot.count);
  }

  // Delegated click / dblclick handlers for hero creature picker
  els.creaturePickerList.addEventListener("click", (e) => {
    const opt = e.target.closest(".picker-option[data-creature-id]");
    if (!opt) return;
    const cid = Number(opt.dataset.creatureId);
    if (Number.isNaN(cid)) return;
    state.selectedCreatureId = cid;
    state.dirtySlot = computeHeroSlotDirty();
    applyHeroPickerSelectionInPlace(false);
    updateSelectedCreatureLabel();
    updateSlotActionState();
  });
  els.creaturePickerList.addEventListener("dblclick", (e) => {
    const opt = e.target.closest(".picker-option[data-creature-id]");
    if (!opt) return;
    const cid = Number(opt.dataset.creatureId);
    if (Number.isNaN(cid)) return;
    state.selectedCreatureId = cid;
    applyHeroPickerSelectionInPlace(false);
    updateSelectedCreatureLabel();
    applySlot();
  });

  els.refreshBtn.addEventListener("click", () => refreshAll());
  els.emptyRefreshBtn.addEventListener("click", () => refreshAll());
  els.heroSearch.addEventListener("input", renderHeroList);

  // Creature search + keyboard nav
  els.creatureSearch.addEventListener("input", () => {
    const hero = currentHero();
    const slotCid = hero ? (hero.army[state.selectedSlot]?.id ?? -1) : -1;
    const prevCid = state.selectedCreatureId;
    renderCreaturePicker({ allowWarMachineId: slotCid >= 0 ? slotCid : null, selectId: null });
    if (state.selectedCreatureId !== null && (state.selectedCreatureId !== prevCid || slotCid < 0)) {
      state.dirtySlot = true;
    }
    updateSlotActionState();
  });
  els.creatureSearch.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const ids = state.heroPicker.matchedIds;
      if (ids.length === 0) return;
      e.preventDefault();
      const curIdx = ids.indexOf(state.selectedCreatureId);
      const delta = e.key === "ArrowDown" ? 1 : -1;
      const nextIdx = curIdx < 0 ? 0 : Math.max(0, Math.min(ids.length - 1, curIdx + delta));
      state.selectedCreatureId = ids[nextIdx];
      state.dirtySlot = computeHeroSlotDirty();
      applyHeroPickerSelectionInPlace(true);
      updateSelectedCreatureLabel();
      updateSlotActionState();
    } else if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      els.slotCount.focus();
      els.slotCount.select();
    }
  });

  // Quantity presets
  document.querySelectorAll("[data-qty-op]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const op = btn.dataset.qtyOp;
      const val = Number.parseInt(btn.dataset.qtyVal, 10) || 0;
      const cur = clampInt(els.slotCount.value, 0, 0, 999999);
      let next = cur;
      if (op === "add") next = cur + val;
      else if (op === "mul") next = Math.max(1, cur) * val;
      else if (op === "set") next = val;
      els.slotCount.value = String(Math.max(0, Math.min(999999, next)));
      state.dirtySlot = computeHeroSlotDirty();
      updateSlotActionState();
      els.slotCount.focus();
    });
  });

  // Unified stats & skills apply/discard
  els.applyHeroAllBtn.addEventListener("click", applyAllHeroChanges);
  els.discardStatsBtn.addEventListener("click", discardHeroStatsDraft);

  // 1-click instant hero stat actions
  els.fullManaBtn.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    const target = computeHeroMaxMana(hero);
    quickApplySingleStat("spell_points", target, `Мана восстановлена (${target}).`);
  });
  els.fullMovBtn.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    const target = Math.max(hero.movement, hero.max_movement || 2000);
    quickApplySingleStat("movement", target, `Очки хода восстановлены (${target}).`);
  });
  els.maxMoraleBtn.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    quickApplySingleStat("morale_bonus", 3, "Бонус морали установлен на +3.");
  });
  els.maxLuckBtn.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    quickApplySingleStat("luck_bonus", 3, "Бонус удачи установлен на +3.");
  });

  els.applySlotBtn.addEventListener("click", applySlot);
  els.clearSlotBtn.addEventListener("click", () => clearSlot(state.selectedSlot));
  els.revertBtn.addEventListener("click", () => {
    if (!currentHero()) return;
    if (confirmWithArming("revert-hero", els.revertBtn, "Точно откатить?")) {
      revertHero();
    }
  });

  // Secondary skills
  els.secSkillLevelBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.newSkillLevel = Number.parseInt(btn.dataset.level, 10) || 3;
      els.secSkillLevelBtns.forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
      const hero = currentHero();
      if (hero) renderSecondarySkillCatalog(hero);
    });
  });

  els.secSkillSearch.addEventListener("input", () => {
    const hero = currentHero();
    if (hero) renderSecondarySkillCatalog(hero);
  });
  els.secSkillSearch.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      const firstTile = els.secSkillCatalog.querySelector(".skill-add-tile:not(:disabled)");
      if (firstTile) {
        e.preventDefault();
        firstTile.click();
      }
    }
  });

  // Spells
  els.toggleSpellbookBtn.addEventListener("click", () => {
    const hero = currentHero();
    if (hero) runSpellAction("spellbook", { enabled: !hero.has_spellbook });
  });
  els.learnAllSpellsBtn.addEventListener("click", () => runSpellBatch("set_all"));
  els.learnAdvSpellsBtn.addEventListener("click", () => runSpellBatch("set_adventure"));
  els.clearSpellsBtn.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero || hero.learned_spells.length === 0) return;
    if (confirmWithArming("clear-spells", els.clearSpellsBtn, "Точно очистить?")) {
      runSpellBatch("clear");
    }
  });
  els.spellResetFiltersBtn?.addEventListener("click", resetSpellFilters);
  els.learnLvl13SpellsBtn?.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    const { lvl13UnlearnedIds } = getFilteredSpellSelection(hero);
    if (lvl13UnlearnedIds.length > 0) runSpellBatch("batch_add", lvl13UnlearnedIds);
  });
  els.learnLvl14SpellsBtn?.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    const { lvl14UnlearnedIds } = getFilteredSpellSelection(hero);
    if (lvl14UnlearnedIds.length > 0) runSpellBatch("batch_add", lvl14UnlearnedIds);
  });
  els.learnFilteredSpellsBtn?.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    const { matchedUnlearnedIds } = getFilteredSpellSelection(hero);
    if (matchedUnlearnedIds.length > 0) runSpellBatch("batch_add", matchedUnlearnedIds);
  });
  els.forgetFilteredSpellsBtn?.addEventListener("click", () => {
    const hero = currentHero();
    if (!hero) return;
    const { matchedLearnedIds } = getFilteredSpellSelection(hero);
    if (matchedLearnedIds.length === 0) return;
    if (matchedLearnedIds.length >= 10) {
      if (confirmWithArming("forget-filtered-spells", els.forgetFilteredSpellsBtn, "Точно убрать?")) {
        runSpellBatch("batch_remove", matchedLearnedIds);
      }
    } else {
      runSpellBatch("batch_remove", matchedLearnedIds);
    }
  });
  els.spellSearch.addEventListener("input", () => {
    disarmConfirmation("forget-filtered-spells");
    const hero = currentHero();
    if (hero) renderSpells(hero);
  });

  els.spellSchoolBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      disarmConfirmation("forget-filtered-spells");
      state.spellSchoolFilter = btn.dataset.school;
      els.spellSchoolBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
      const hero = currentHero();
      if (hero) renderSpells(hero);
    });
  });

  els.spellLevelBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      disarmConfirmation("forget-filtered-spells");
      state.spellLevelFilter = btn.dataset.level || "0";
      els.spellLevelBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
      const hero = currentHero();
      if (hero) renderSpells(hero);
    });
  });

  els.spellAdvOnlyBtn.addEventListener("click", () => {
    disarmConfirmation("forget-filtered-spells");
    state.spellAdvOnly = !state.spellAdvOnly;
    els.spellAdvOnlyBtn.classList.toggle("is-active", state.spellAdvOnly);
    els.spellAdvOnlyBtn.setAttribute("aria-pressed", state.spellAdvOnly ? "true" : "false");
    const hero = currentHero();
    if (hero) renderSpells(hero);
  });

  // Artifacts
  els.artTransferTarget?.addEventListener("change", () => {
    disarmConfirmation("transfer-dups-bp");
    disarmConfirmation("transfer-all-bp");
    const nextIdx = Number.parseInt(els.artTransferTarget.value, 10);
    state.artTransferTargetIndex = Number.isNaN(nextIdx) ? null : nextIdx;
    const hero = currentHero();
    if (hero) updateArtTransferDependentUI(hero);
  });
  els.artTransferTarget?.addEventListener("blur", () => {
    const hero = currentHero();
    if (hero) renderArtTransferBar(hero);
  });
  els.artTransferJumpBtn?.addEventListener("click", () => {
    const prevHero = currentHero();
    const target = resolveArtTransferTarget(prevHero);
    if (!prevHero || !target) return;
    disarmAllConfirmations();
    state.artTransferTargetIndex = prevHero.index;
    state.selectedHeroIndex = target.index;
    clearHeroDirty();
    updateHeroListSelection();
    renderEditor();
    if (state.connected) {
      syncState({ fromFocus: false });
    }
  });
  els.artTransferModeBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      disarmConfirmation("transfer-dups-bp");
      disarmConfirmation("transfer-all-bp");
      const mode = btn.dataset.mode === "backpack" ? "backpack" : "auto";
      state.artTransferMode = mode;
      els.artTransferModeBtns.forEach((b) => {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", active ? "true" : "false");
      });
      const hero = currentHero();
      if (hero) updateArtTransferDependentUI(hero);
    });
  });
  els.transferArtBtn?.addEventListener("click", () => {
    const hero = currentHero();
    const target = resolveArtTransferTarget(hero);
    if (!hero || !target || els.transferArtBtn.disabled) return;
    const activeSlot =
      hero.body_artifacts.find((s) => s.slot === state.selectedBodySlot) || hero.body_artifacts[0];
    if (!activeSlot || activeSlot.id < 0 || activeSlot.locked) return;
    transferArtifact({
      fromHeroIndex: hero.index,
      toHeroIndex: target.index,
      sourceType: "body",
      sourceIndex: activeSlot.slot,
      targetMode: state.artTransferMode,
      expectedArtifactId: activeSlot.id,
      expectedSubtype: activeSlot.subtype,
    });
  });
  els.transferDupsBpBtn?.addEventListener("click", () => {
    const hero = currentHero();
    const target = resolveArtTransferTarget(hero);
    const dupState = getTransferDupsBpState(hero, target);
    if (!hero || !target || dupState.disabled || els.transferDupsBpBtn.disabled) return;
    const runDups = () =>
      transferArtifact({
        fromHeroIndex: hero.index,
        toHeroIndex: target.index,
        sourceType: "backpack_duplicates",
        sourceIndex: 0,
        targetMode: "backpack",
      });
    if (dupState.count >= 2) {
      if (
        confirmWithArming(
          "transfer-dups-bp",
          els.transferDupsBpBtn,
          `Передать (${dupState.count})?`,
          dupState.count
        )
      ) {
        runDups();
      }
    } else {
      runDups();
    }
  });
  els.transferAllBpBtn?.addEventListener("click", () => {
    const hero = currentHero();
    const target = resolveArtTransferTarget(hero);
    if (!hero || !target || hero.backpack.length === 0 || els.transferAllBpBtn.disabled) return;
    const runAll = () =>
      transferArtifact({
        fromHeroIndex: hero.index,
        toHeroIndex: target.index,
        sourceType: "backpack_all",
        sourceIndex: 0,
        targetMode: state.artTransferMode,
      });
    if (hero.backpack.length >= 2) {
      if (
        confirmWithArming(
          "transfer-all-bp",
          els.transferAllBpBtn,
          `Точно передать (${hero.backpack.length})?`,
          hero.backpack.length
        )
      ) {
        runAll();
      }
    } else {
      runAll();
    }
  });
  els.artEquipSearch.addEventListener("input", () => {
    const hero = currentHero();
    if (hero) renderArtEquipList(hero, null, { preserveScroll: false });
  });
  els.artEquipSearch.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      const firstOpt =
        els.artEquipList.querySelector(".picker-option:not(:disabled):not(.is-selected)") ||
        els.artEquipList.querySelector(".picker-option:not(:disabled)");
      if (firstOpt) {
        e.preventDefault();
        firstOpt.click();
      }
    }
  });
  els.unequipArtBtn.addEventListener("click", () => equipArtifact(-1));

  els.artBpSearch.addEventListener("input", () => {
    const hero = currentHero();
    if (hero) renderArtBpCatalog(hero, { preserveScroll: false });
  });
  els.artBpSearch.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      const firstOpt = els.artBpList.querySelector(".picker-option:not(:disabled)");
      if (firstOpt) {
        e.preventDefault();
        firstOpt.click();
      }
    }
  });

  // Resources
  els.applyResBtn.addEventListener("click", () => applyResources());
  els.discardResBtn.addEventListener("click", discardResourcesDraft);
  els.revertResBtn.addEventListener("click", () => {
    if (state.selectedResourceOwner === null) return;
    if (confirmWithArming("revert-resources", els.revertResBtn, "Точно откатить?")) {
      revertResources();
    }
  });

  // Grail & Map
  els.grailFocusBtn.addEventListener("click", () => {
    const g = state.map?.grail;
    if (!g?.has_grail) return;
    const targetLayer = g.z === 1 ? 1 : 0;
    state.mapLayer = targetLayer;
    const reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reduceMotion) {
      state.grailPingUntil = Date.now() + 900;
    }
    const landPart = g.land_name ? ` — ${g.land_name}` : "";
    els.grailHoverInfo.textContent = `(${g.x}, ${g.y})${landPart} · ★ Грааль`;
    renderGrailMap();
    setStatus(`Грааль: X ${g.x}, Y ${g.y} (${targetLayer === 1 ? "Подземелье" : "Наземный мир"}).`, "info");
  });
  els.mapLayer0Btn.addEventListener("click", () => {
    state.mapLayer = 0;
    renderGrailMap();
  });
  els.mapLayer1Btn.addEventListener("click", () => {
    if (state.map?.has_underground) {
      state.mapLayer = 1;
      renderGrailMap();
    }
  });
  [els.mapShowTowns, els.mapShowHeroes, els.mapShowGrid].forEach((cb) => {
    cb.addEventListener("change", renderGrailMap);
  });
  els.grailCanvas.addEventListener("mousemove", (e) => handleMapHover(e.clientX, e.clientY));
  els.grailCanvas.addEventListener("click", (e) => handleMapClick(e.clientX, e.clientY));
  els.grailCanvas.addEventListener("mouseleave", () => {
    state.lastHoveredCellKey = "";
    els.grailHoverInfo.textContent = "Наведите курсор на карту…";
  });

  // Primary skill steppers (Shift+click = ±5)
  document.querySelectorAll(".step-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      const key = btn.dataset.skill;
      const baseDelta = Number.parseInt(btn.dataset.delta, 10);
      const delta = e.shiftKey ? baseDelta * 5 : baseDelta;
      const input = skillInputs[key];
      if (!input) return;
      const cur = clampInt(input.value, 0, 0, 127);
      const next = Math.max(0, Math.min(127, cur + delta));
      input.value = String(next);
      const hero = currentHero();
      if (hero && next === hero[key]) {
        state.dirtySkills.delete(key);
      } else {
        state.dirtySkills.add(key);
      }
      updateDirtyIndicators();
    });
  });

  Object.entries(skillInputs).forEach(([key, input]) => {
    input.addEventListener("input", () => {
      const hero = currentHero();
      if (hero && input.value.trim() === String(hero[key])) {
        state.dirtySkills.delete(key);
      } else {
        state.dirtySkills.add(key);
      }
      updateDirtyIndicators();
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        applyAllHeroChanges();
      }
    });
  });

  // Bidirectional Experience <-> Level
  els.statExp.addEventListener("input", () => {
    state.lastTouchedExpOrLevel = "experience";
    const raw = els.statExp.value.trim();
    const parsed = Number.parseInt(raw, 10);
    if (raw === "" || Number.isNaN(parsed)) {
      state.dirtyStats.add("experience");
      state.lastEditedExpOrLevel = "experience";
      updateDirtyIndicators();
      return;
    }
    const xp = clampInt(raw, 0, 0, MAX_EXPERIENCE);
    const lvl = levelForXp(xp);
    els.statLevel.value = String(lvl);

    const hero = currentHero();
    if (hero && xp === hero.experience && lvl === hero.level) {
      state.dirtyStats.delete("experience");
      state.dirtyStats.delete("level");
      state.lastEditedExpOrLevel = null;
    } else {
      state.dirtyStats.add("experience");
      state.dirtyStats.add("level");
      state.lastEditedExpOrLevel = "experience";
    }
    updateDirtyIndicators();
  });

  els.statLevel.addEventListener("input", () => {
    state.lastTouchedExpOrLevel = "level";
    const raw = els.statLevel.value.trim();
    const parsed = Number.parseInt(raw, 10);
    if (raw === "" || Number.isNaN(parsed)) {
      state.dirtyStats.add("level");
      state.lastEditedExpOrLevel = "level";
      updateDirtyIndicators();
      return;
    }
    const lvl = clampInt(raw, 1, 1, MAX_XP_LEVEL);
    const xp = xpForLevel(lvl);
    els.statExp.value = String(xp);

    const hero = currentHero();
    if (hero && lvl === hero.level && xp === hero.experience) {
      state.dirtyStats.delete("level");
      state.dirtyStats.delete("experience");
      state.lastEditedExpOrLevel = null;
    } else {
      state.dirtyStats.add("level");
      state.dirtyStats.add("experience");
      state.lastEditedExpOrLevel = "level";
    }
    updateDirtyIndicators();
  });

  els.statLevel.addEventListener("blur", () => {
    const raw = els.statLevel.value.trim();
    const parsed = Number.parseInt(raw, 10);
    if (raw !== "" && !Number.isNaN(parsed) && (parsed < 1 || parsed > MAX_XP_LEVEL)) {
      els.statLevel.value = String(clampInt(raw, 1, 1, MAX_XP_LEVEL));
    }
  });

  // Morale & Luck steppers (Shift+click = ±3)
  const statStepInputs = {
    morale_bonus: els.statMorale,
    luck_bonus: els.statLuck,
  };
  document.querySelectorAll(".stat-step-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      const key = btn.dataset.stat;
      const baseDelta = Number.parseInt(btn.dataset.delta, 10);
      const delta = e.shiftKey ? baseDelta * 3 : baseDelta;
      const input = statStepInputs[key];
      if (!input) return;
      const cur = clampInt(input.value, 0, -127, 127);
      const next = Math.max(-127, Math.min(127, cur + delta));
      input.value = String(next);
      const hero = currentHero();
      if (hero && next === (hero[key] ?? 0)) {
        state.dirtyStats.delete(key);
      } else {
        state.dirtyStats.add(key);
      }
      updateDirtyIndicators();
    });
  });

  [
    ["spell_points", els.statMana],
    ["movement", els.statMovement],
    ["morale_bonus", els.statMorale],
    ["luck_bonus", els.statLuck],
  ].forEach(([key, input]) => {
    input.addEventListener("input", () => {
      const hero = currentHero();
      if (hero && input.value.trim() === String(hero[key] ?? 0)) {
        state.dirtyStats.delete(key);
      } else {
        state.dirtyStats.add(key);
      }
      updateDirtyIndicators();
    });
  });

  [els.statExp, els.statLevel, els.statMana, els.statMovement, els.statMorale, els.statLuck].forEach((input) => {
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        applyAllHeroChanges();
      }
    });
  });

  els.slotCount.addEventListener("input", () => {
    state.dirtySlot = computeHeroSlotDirty();
    updateSlotActionState();
  });
  els.slotCount.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      applySlot();
    }
  });

  async function handleCtrlS() {
    if (!state.connected) return;
    if (state.activeTab === "army") {
      const targetHeroIndex = state.selectedHeroIndex;
      const hasStatsDirty = state.dirtySkills.size > 0 || state.dirtyStats.size > 0;
      const hasSlotDirty = state.dirtySlot;
      if (!hasStatsDirty && !hasSlotDirty) {
        setStatus("Нет несохранённых изменений.", "info");
        return;
      }
      if (hasStatsDirty) {
        await applyAllHeroChanges();
      }
      if (state.selectedHeroIndex === targetHeroIndex && state.dirtySlot) {
        await applySlot();
      }
    } else if (state.activeTab === "resources") {
      if (state.dirtyResources.size === 0) {
        setStatus("Нет несохранённых изменений ресурсов.", "info");
        return;
      }
      await applyResources();
    } else if (state.activeTab === "town" && state.townSubTab === "army") {
      if (!state.dirtyTownSlot) {
        setStatus("Нет несохранённых изменений гарнизона.", "info");
        return;
      }
      applyTownSlot();
    }
  }

  // Global keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if (e.key === "F5") {
      e.preventDefault();
      refreshAll();
      return;
    }

    const lowerKey = (e.key || "").toLowerCase();
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === "KeyS" || lowerKey === "s" || lowerKey === "ы")) {
      e.preventDefault();
      handleCtrlS();
      return;
    }

    if (e.altKey && !e.ctrlKey && !e.metaKey) {
      const digitMatch = /^Digit([1-7])$/.exec(e.code || "");
      const numStr = digitMatch ? digitMatch[1] : e.key >= "1" && e.key <= "7" ? e.key : null;
      if (numStr) {
        const tab = TAB_ORDER[Number(numStr) - 1];
        const tabBtn = document.querySelector(`.tab-btn[data-tab="${tab}"]`);
        if (tab && tabBtn && !tabBtn.disabled) {
          e.preventDefault();
          switchTab(tab);
        }
        return;
      }
    }

    if (e.key === "Escape") {
      if (state.confirmStates.size > 0) {
        e.preventDefault();
        disarmAllConfirmations();
        return;
      }
      const active = document.activeElement;
      if (active && active.tagName === "INPUT" && active.type === "search" && active.value !== "") {
        e.preventDefault();
        active.value = "";
        active.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
  });

  // Theme toggle (defaults to OS/device preference)
  const THEME_STORAGE_KEY = "hota_editor_theme";
  const themeMediaQuery =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: light)")
      : null;

  function getSystemTheme() {
    return themeMediaQuery && themeMediaQuery.matches ? "light" : "dark";
  }

  function applyTheme(theme) {
    const resolved = theme === "light" ? "light" : "dark";
    document.documentElement.dataset.theme = resolved;
    if (els.themeToggleBtn) {
      const nextLabel =
        resolved === "dark" ? "Переключить на дневной режим" : "Переключить на ночной режим";
      els.themeToggleBtn.title = nextLabel;
      els.themeToggleBtn.setAttribute("aria-label", nextLabel);
    }
  }

  function initTheme() {
    let saved = window.__INITIAL_THEME__ === "light" || window.__INITIAL_THEME__ === "dark"
      ? window.__INITIAL_THEME__
      : null;
    if (!saved) {
      try {
        const ls = localStorage.getItem(THEME_STORAGE_KEY);
        if (ls === "light" || ls === "dark") saved = ls;
      } catch (_) {}
    }
    applyTheme(saved || getSystemTheme());

    if (els.themeToggleBtn) {
      els.themeToggleBtn.addEventListener("click", () => {
        const current = document.documentElement.dataset.theme === "light" ? "light" : "dark";
        const next = current === "dark" ? "light" : "dark";
        window.__INITIAL_THEME__ = next;
        applyTheme(next);
        try {
          localStorage.setItem(THEME_STORAGE_KEY, next);
        } catch (_) {}
        api("/api/theme", {
          method: "POST",
          body: JSON.stringify({ theme: next }),
        }).catch(() => {});
      });
    }

    if (themeMediaQuery) {
      const onSystemThemeChange = () => {
        let manual = window.__INITIAL_THEME__ === "light" || window.__INITIAL_THEME__ === "dark"
          ? window.__INITIAL_THEME__
          : null;
        if (!manual) {
          try {
            const ls = localStorage.getItem(THEME_STORAGE_KEY);
            if (ls === "light" || ls === "dark") manual = ls;
          } catch (_) {}
        }
        if (!manual) {
          applyTheme(getSystemTheme());
        }
      };
      if (typeof themeMediaQuery.addEventListener === "function") {
        themeMediaQuery.addEventListener("change", onSystemThemeChange);
      } else if (typeof themeMediaQuery.addListener === "function") {
        themeMediaQuery.addListener(onSystemThemeChange);
      }
    }
  }

  initTheme();

  /* ================================================================== */
  /* TOWN / CASTLE EDITOR                                               */
  /* ================================================================== */
  function updateTownTabBadge() {
    if (!els.tabBadgeTowns) return;
    let ownCount = 0;
    for (let i = 0; i < state.towns.length; i++) {
      if (state.towns[i].is_active_player) ownCount++;
    }
    els.tabBadgeTowns.textContent = String(ownCount > 0 ? ownCount : state.towns.length);
  }

  function updateTownSubTabBadges(town) {
    if (!town) return;
    const meta = state.townBuildingsMeta.get(String(town.type));
    const bldgList = meta ? meta.list : (state.townBuildings[String(town.type)] || []);
    const builtSet = new Set(town.built_ids || []);
    let builtCount = 0;
    for (let i = 0; i < bldgList.length; i++) {
      if (builtSet.has(bldgList[i].id)) builtCount++;
    }
    const totalCount = bldgList.length || 1;
    if (els.townSubBadgeBuildings) {
      els.townSubBadgeBuildings.textContent = `${builtCount}/${totalCount}`;
    }

    let occupiedArmy = 0;
    for (let i = 0; i < 7; i++) {
      const s = town.army[i];
      if (s && s.id >= 0 && s.count > 0) occupiedArmy++;
    }
    if (els.townSubBadgeArmy) {
      els.townSubBadgeArmy.textContent = `${occupiedArmy}/7`;
    }

    const occupiedHeroes = (town.garrison_hero ? 1 : 0) + (town.visiting_hero ? 1 : 0);
    if (els.townSubBadgeHeroes) {
      els.townSubBadgeHeroes.textContent = `${occupiedHeroes}/2`;
    }
  }

  function currentTown() {
    return state.townsByIndex.get(state.selectedTownIndex) || null;
  }

  function enqueueTownMutation(task) {
    const next = state.townWriteChain.then(task, task);
    state.townWriteChain = next.catch(() => {});
    return next;
  }

  function applyTownApiResponse(res, fallbackMsg) {
    if (Array.isArray(res.towns_detail)) {
      setTowns(res.towns_detail);
    } else if (res.town) {
      upsertTown(res.town);
    }
    if (Array.isArray(res.heroes)) {
      setHeroes(res.heroes);
      renderHeroList();
      const selHero = currentHero();
      if (selHero) updateHeroHeader(selHero);
    }
    renderTownEditor();
    setStatus(res.message || fallbackMsg, "ok");
  }

  function filteredTowns() {
    const hasOwn = state.towns.some((t) => t.is_active_player);
    if (state.townOwnerFilter === "active" && hasOwn) {
      return state.towns.filter((t) => t.is_active_player);
    }
    return state.towns;
  }

  function updateTownSlotActionState() {
    const town = currentTown();
    const slot = town ? town.army[state.townSelectedSlot] : null;
    if (!slot || !els.townApplySlotBtn || !els.townClearSlotBtn) {
      els.townSlotEditor?.classList.remove("is-dirty");
      return;
    }
    const isEmpty = slot.id < 0 || slot.count <= 0;
    const rawCount = els.townSlotCount ? els.townSlotCount.value.trim() : "0";
    const count = rawCount === "" ? 0 : clampInt(rawCount, 0, 0, 9999999);
    const hasCreature = state.townSelectedCreatureId !== null && !Number.isNaN(state.townSelectedCreatureId);
    const differs = isEmpty
      ? hasCreature && count > 0
      : state.townSelectedCreatureId !== slot.id || count !== slot.count;
    const isDirtyVisual = state.dirtyTownSlot && differs;
    const elevatePrimary = isEmpty ? hasCreature && count > 0 : differs;

    els.townApplySlotBtn.classList.toggle("btn-primary", elevatePrimary);
    els.townApplySlotBtn.classList.toggle("btn-secondary", !elevatePrimary);
    els.townSlotEditor?.classList.toggle("is-dirty", isDirtyVisual);
    els.townClearSlotBtn.disabled = isEmpty;
    els.townClearSlotBtn.title = isEmpty ? "Слот уже пуст" : "Очистить выбранный слот гарнизона";
  }

  function updateTownSelectedCreatureLabel() {
    if (!els.townSlotSelectedCreature) return;
    const chosen = state.creaturesById.get(state.townSelectedCreatureId);
    els.townSlotSelectedCreature.textContent = chosen
      ? `${chosen.name} (${chosen.town_name})`
      : "Не выбрано";
  }

  function applyTownPickerSelectionInPlace(scrollIntoView = true) {
    const picker = state.townPicker;
    const prevBtn = picker.selectedBtn;
    const nextBtn = picker.btnById.get(state.townSelectedCreatureId) || null;
    if (prevBtn && prevBtn !== nextBtn) {
      prevBtn.classList.remove("is-selected");
      prevBtn.setAttribute("aria-selected", "false");
    }
    if (nextBtn) {
      nextBtn.classList.add("is-selected");
      nextBtn.setAttribute("aria-selected", "true");
      if (scrollIntoView && typeof nextBtn.scrollIntoView === "function") {
        nextBtn.scrollIntoView({ block: "nearest" });
      }
    }
    picker.selectedBtn = nextBtn;
  }

  function renderTownCreaturePicker({ selectId = null } = {}) {
    if (!els.townCreaturePickerList || !els.townCreatureSearch) return;
    const q = els.townCreatureSearch.value.trim().toLowerCase();
    const listKey = `${state.catalogVersion}|${q}`;
    const picker = state.townPicker;

    if (picker.listKey === listKey && els.townCreaturePickerList.childElementCount > 0) {
      if (selectId !== null && picker.btnById.has(selectId)) {
        state.townSelectedCreatureId = selectId;
      } else if (state.townSelectedCreatureId !== null && picker.btnById.has(state.townSelectedCreatureId)) {
        // keep current
      } else {
        state.townSelectedCreatureId = picker.matchedIds[0] ?? null;
      }
      updateTownSelectedCreatureLabel();
      applyTownPickerSelectionInPlace(true);
      updateTownSlotActionState();
      return;
    }

    const matched = [];
    for (let i = 0; i < state.creatures.length; i++) {
      const c = state.creatures[i];
      if (c.is_war_machine) continue;
      if (q && !(c._searchText || `${c.name} ${c.plural} ${c.town_name}`.toLowerCase()).includes(q)) continue;
      matched.push(c);
    }

    const matchedIds = new Array(matched.length);
    const matchedIdSet = new Set();
    for (let i = 0; i < matched.length; i++) {
      const id = matched[i].id;
      matchedIds[i] = id;
      matchedIdSet.add(id);
    }

    if (selectId !== null && matchedIdSet.has(selectId)) {
      state.townSelectedCreatureId = selectId;
    } else if (state.townSelectedCreatureId !== null && matchedIdSet.has(state.townSelectedCreatureId)) {
      // keep current
    } else {
      state.townSelectedCreatureId = matched[0]?.id ?? null;
    }

    updateTownSelectedCreatureLabel();
    els.townCreaturePickerList.textContent = "";
    picker.listKey = listKey;
    picker.btnById = new Map();
    picker.selectedBtn = null;
    picker.matchedIds = matchedIds;

    if (matched.length === 0) {
      const empty = document.createElement("div");
      empty.className = "picker-empty";
      empty.textContent = "Существа не найдены";
      els.townCreaturePickerList.appendChild(empty);
      updateTownSlotActionState();
      return;
    }

    const frag = document.createDocumentFragment();
    let selectedBtn = null;
    for (let i = 0; i < matched.length; i++) {
      const c = matched[i];
      const opt = document.createElement("button");
      opt.type = "button";
      opt.className = "picker-option";
      const isSel = c.id === state.townSelectedCreatureId;
      if (isSel) {
        opt.classList.add("is-selected");
        selectedBtn = opt;
      }
      opt.setAttribute("role", "option");
      opt.setAttribute("aria-selected", isSel ? "true" : "false");
      opt.dataset.creatureId = String(c.id);

      const crIcon = createGameIcon("creatures", c.id, "picker-option-icon");
      const nm = document.createElement("span");
      nm.className = "picker-option-name";
      nm.textContent = c.name;
      const meta = document.createElement("span");
      meta.className = "picker-option-meta";
      meta.textContent = c.town_name;
      if (crIcon) {
        opt.append(crIcon, nm, meta);
      } else {
        opt.append(nm, meta);
      }

      picker.btnById.set(c.id, opt);
      frag.appendChild(opt);
    }
    els.townCreaturePickerList.appendChild(frag);
    picker.selectedBtn = selectedBtn;

    if (selectedBtn && typeof selectedBtn.scrollIntoView === "function") {
      selectedBtn.scrollIntoView({ block: "nearest" });
    }
    updateTownSlotActionState();
  }

  function renderTownSlots(town) {
    if (!els.townSlotsList) return;
    els.townSlotsList.textContent = "";
    let occupied = 0;
    const frag = document.createDocumentFragment();
    for (let i = 0; i < 7; i++) {
      const slot = town.army[i] || { id: -1, name: "", count: 0 };
      const isSel = i === state.townSelectedSlot;
      const isEmpty = slot.id < 0 || slot.count <= 0;
      if (!isEmpty) occupied++;

      const row = document.createElement("div");
      row.className = "slot-row";
      row.setAttribute("role", "option");
      row.setAttribute("tabindex", "0");
      row.setAttribute("aria-selected", isSel ? "true" : "false");
      if (isSel) row.classList.add("is-selected");
      if (isEmpty) row.classList.add("is-empty");

      const num = document.createElement("span");
      num.className = "slot-num";
      num.textContent = String(i + 1);

      const slotIcon = !isEmpty ? createGameIcon("creatures", slot.id, "slot-creature-icon") : null;

      const name = document.createElement("span");
      name.className = "slot-name";
      name.textContent = isEmpty ? "Пустой слот" : slot.name;
      if (!isEmpty) name.title = slot.name;

      const qty = document.createElement("span");
      qty.className = "slot-qty";
      qty.textContent = isEmpty ? "—" : slot.count.toLocaleString("ru-RU");

      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "slot-inline-clear";
      clearBtn.innerHTML = ICONS.close;
      clearBtn.setAttribute("aria-label", `Очистить слот ${i + 1} гарнизона`);
      if (isEmpty) {
        clearBtn.style.visibility = "hidden";
        clearBtn.tabIndex = -1;
      } else {
        clearBtn.title = `Очистить слот ${i + 1}`;
      }
      clearBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!isEmpty && !clearBtn.disabled) {
          clearBtn.disabled = true;
          clearTownSlot(i).then((ok) => {
            if (!ok && clearBtn.isConnected) clearBtn.disabled = false;
          });
        }
      });

      if (slotIcon) {
        row.append(num, slotIcon, name, qty, clearBtn);
      } else {
        row.append(num, name, qty, clearBtn);
      }
      row.addEventListener("click", () => selectTownSlot(i, true));
      row.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectTownSlot(i, true);
        }
      });
      frag.appendChild(row);
    }
    els.townSlotsList.appendChild(frag);
    if (els.townArmyCount) els.townArmyCount.textContent = `${occupied}/7`;
    if (els.townSubBadgeArmy) els.townSubBadgeArmy.textContent = `${occupied}/7`;
    if (els.townClearArmyBtn) {
      els.townClearArmyBtn.disabled = occupied === 0;
      els.townClearArmyBtn.title =
        occupied === 0 ? "Гарнизон уже пуст" : "Очистить все отряды в гарнизоне замка";
      if (occupied === 0) disarmConfirmation("town-clear-army");
    }
  }

  function selectTownSlot(slotIdx, fromClick = false) {
    state.townSelectedSlot = Math.max(0, Math.min(6, slotIdx));
    state.dirtyTownSlot = false;
    if (els.townSlotEditorTitle) {
      els.townSlotEditorTitle.textContent = `Слот ${state.townSelectedSlot + 1}`;
    }
    const town = currentTown();
    if (!town) return;
    renderTownSlots(town);
    const slot = town.army[state.townSelectedSlot] || { id: -1, count: 0 };
    if (slot.id >= 0 && slot.count > 0) {
      const q = els.townCreatureSearch ? els.townCreatureSearch.value.trim().toLowerCase() : "";
      const slotCreature = state.creaturesById.get(slot.id);
      const matchesCurrentSearch =
        !q ||
        (slotCreature &&
          (slotCreature._searchText || `${slotCreature.name} ${slotCreature.plural} ${slotCreature.town_name}`.toLowerCase())
            .includes(q));
      if (!matchesCurrentSearch && els.townCreatureSearch) {
        els.townCreatureSearch.value = "";
      }
      renderTownCreaturePicker({ selectId: slot.id });
      if (els.townSlotCount) {
        els.townSlotCount.value = String(slot.count);
        if (fromClick) {
          els.townSlotCount.focus();
          els.townSlotCount.select();
        }
      }
    } else {
      renderTownCreaturePicker();
      if (els.townSlotCount) {
        els.townSlotCount.value = "30";
      }
      if (fromClick && els.townCreatureSearch) {
        els.townCreatureSearch.focus();
      }
    }
    updateTownSlotActionState();
  }

  function renderTownBuildings(town) {
    if (!els.townBuildingsGroups) return;
    const typeKey = String(town.type);
    const meta = state.townBuildingsMeta.get(typeKey);
    const list = meta ? meta.list : (state.townBuildings[typeKey] || []);
    const byId = meta ? meta.byId : new Map(list.map((b) => [b.id, b]));
    const groups = meta
      ? meta.groups
      : TOWN_BLDG_GROUPS.map((g) => ({
          key: g.key,
          title: g.title,
          items: list.filter((b) => b.category === g.key),
        })).filter((g) => g.items.length > 0);
    const builtSet = new Set(town.built_ids || []);
    const buildableSet = new Set(town.buildable_ids || []);
    const hasMask = buildableSet.size > 0;

    // Progress counter & bar (only counts actual buildings in catalog)
    let builtCount = 0;
    for (let i = 0; i < list.length; i++) {
      if (builtSet.has(list[i].id)) builtCount++;
    }
    const totalCount = list.length || 1;
    const pct = Math.max(0, Math.min(100, Math.round((builtCount / totalCount) * 100)));
    if (els.townBuiltCount) {
      els.townBuiltCount.textContent = `${builtCount} / ${totalCount}`;
    }
    if (els.townSubBadgeBuildings) {
      els.townSubBadgeBuildings.textContent = `${builtCount}/${totalCount}`;
    }
    if (els.townProgressFill) {
      els.townProgressFill.style.width = `${pct}%`;
    }

    const shipyardAllowed = hasMask && buildableSet.has(6);
    const dependsOnBlockedShipyard = (b) =>
      !shipyardAllowed && (b.id === 6 || (Array.isArray(b.prereqs) && b.prereqs.includes(6)));
    const isEligibleForBuildAll = (b, includeGrail) => {
      if (b.category === "grail" && !includeGrail) return false;
      if (b.id === 6 && !shipyardAllowed) return false;
      if (b.id === 20 && town.type !== 10 && !buildableSet.has(20)) return false;
      if (Array.isArray(b.prereqs) && b.prereqs.includes(6) && !shipyardAllowed) return false;
      return !hasMask || buildableSet.has(b.id) || b.category === "grail";
    };
    let canBuildAllNoGrail = false;
    let canBuildAllWithGrail = false;
    for (let i = 0; i < list.length; i++) {
      const b = list[i];
      if (builtSet.has(b.id)) continue;
      if (!canBuildAllNoGrail && isEligibleForBuildAll(b, false)) canBuildAllNoGrail = true;
      if (!canBuildAllWithGrail && isEligibleForBuildAll(b, true)) canBuildAllWithGrail = true;
      if (canBuildAllNoGrail && canBuildAllWithGrail) break;
    }
    if (els.townBuildAllBtn) {
      els.townBuildAllBtn.disabled = !canBuildAllNoGrail;
      els.townBuildAllBtn.title = canBuildAllNoGrail
        ? "Возвести все доступные постройки без Грааля"
        : "Все доступные постройки (без Грааля) уже возведены";
    }
    if (els.townBuildAllGrailBtn) {
      els.townBuildAllGrailBtn.disabled = !canBuildAllWithGrail;
      els.townBuildAllGrailBtn.title = canBuildAllWithGrail
        ? "Возвести все доступные постройки и Грааль"
        : "Все доступные постройки и Грааль уже возведены";
    }

    // 1. Progressive Upgrade Chains (Hick's Law: 3 clean selectors instead of 12 checkboxes)
    if (els.townChainsGrid) {
      els.townChainsGrid.textContent = "";
      const chainsFrag = document.createDocumentFragment();
      for (const ch of TOWN_CHAINS) {
        let curIdx = -1;
        for (let i = 0; i < ch.ids.length; i++) {
          if (builtSet.has(ch.ids[i])) curIdx = i;
        }
        const card = document.createElement("div");
        card.className = "town-chain-card";

        const head = document.createElement("div");
        head.className = "town-chain-head";
        const title = document.createElement("span");
        title.className = "town-chain-title";
        title.textContent = ch.title;
        const cur = document.createElement("span");
        cur.className = "town-chain-current";
        cur.textContent = curIdx >= 0 ? (byId.get(ch.ids[curIdx])?.name || ch.labels[curIdx]) : "Нет";
        head.append(title, cur);

        const steps = document.createElement("div");
        steps.className = "town-chain-steps";

        if (ch.allowNone) {
          const noneBtn = document.createElement("button");
          noneBtn.type = "button";
          noneBtn.className = "town-tier-btn";
          if (curIdx === -1) noneBtn.classList.add("is-active");
          noneBtn.textContent = "Нет";
          noneBtn.title = "Снять все уровни";
          noneBtn.addEventListener("click", () => {
            if (curIdx !== -1) toggleTownBuilding(ch.ids[0], false);
          });
          steps.appendChild(noneBtn);
        }

        ch.ids.forEach((bid, idx) => {
          const bObj = byId.get(bid);
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "town-tier-btn";
          if (idx === curIdx) btn.classList.add("is-active");
          else if (idx < curIdx) btn.classList.add("is-reached");
          btn.textContent = ch.labels[idx];
          btn.title = bObj ? bObj.name : ch.labels[idx];
          btn.addEventListener("click", () => {
            if (idx === curIdx) return;
            if (idx > curIdx) {
              toggleTownBuilding(bid, true);
            } else {
              // Demote cleanly by disabling the next tier above target (cascades higher tiers off)
              toggleTownBuilding(ch.ids[idx + 1], false);
            }
          });
          steps.appendChild(btn);
        });

        card.append(head, steps);
        chainsFrag.appendChild(card);
      }
      els.townChainsGrid.appendChild(chainsFrag);
    }

    // 2. Unified Dwellings 1–7 rows (Miller's Law: 7 rows instead of 14 scattered buttons)
    if (els.townDwellingsGrid) {
      els.townDwellingsGrid.textContent = "";
      const recByTier = new Map();
      const recs = town.recruits || [];
      for (let i = 0; i < recs.length; i++) {
        recByTier.set(recs[i].tier, recs[i]);
      }
      const dwellFrag = document.createDocumentFragment();
      for (let tier = 0; tier < 7; tier++) {
        const baseId = 30 + tier;
        const upgId = 37 + tier;
        const isBase = builtSet.has(baseId);
        const isUpg = builtSet.has(upgId);
        const rec = recByTier.get(tier);
        const baseObj = byId.get(baseId);
        const upgObj = byId.get(upgId);

        const row = document.createElement("div");
        row.className = "town-dwelling-row";
        if (isUpg) row.classList.add("is-upg");
        else if (isBase) row.classList.add("is-built");

        const info = document.createElement("div");
        info.className = "town-dwelling-info";
        const badge = document.createElement("span");
        badge.className = "town-dwelling-tier";
        badge.textContent = String(tier + 1);

        const textWrap = document.createElement("div");
        textWrap.className = "town-dwelling-text";
        const name = document.createElement("span");
        name.className = "town-dwelling-name";
        name.textContent = rec?.label || baseObj?.name || `Уровень ${tier + 1}`;
        name.title = isUpg ? (upgObj?.name || name.textContent) : (baseObj?.name || name.textContent);
        const sub = document.createElement("span");
        sub.className = "town-dwelling-sub";
        sub.textContent = isUpg
          ? `Ул. · найм: ${rec?.count ?? 0}`
          : isBase
            ? `Баз. · найм: ${rec?.count ?? 0}`
            : (baseObj?.name || "Не построено");
        textWrap.append(name, sub);
        info.append(badge, textWrap);

        const seg = document.createElement("div");
        seg.className = "town-dwelling-seg";

        const btnNone = document.createElement("button");
        btnNone.type = "button";
        btnNone.className = "town-dw-btn";
        if (!isBase && !isUpg) btnNone.classList.add("is-active");
        btnNone.textContent = "Нет";
        btnNone.title = "Убрать жилище";
        btnNone.addEventListener("click", () => {
          if (isBase || isUpg) toggleTownBuilding(baseId, false);
        });

        const btnBase = document.createElement("button");
        btnBase.type = "button";
        btnBase.className = "town-dw-btn is-base";
        if (isBase && !isUpg) btnBase.classList.add("is-active");
        btnBase.textContent = "Баз.";
        btnBase.title = baseObj?.name || "Базовое жилище";
        btnBase.addEventListener("click", () => {
          if (isUpg) toggleTownBuilding(upgId, false);
          else if (!isBase) toggleTownBuilding(baseId, true);
        });

        const btnUpg = document.createElement("button");
        btnUpg.type = "button";
        btnUpg.className = "town-dw-btn is-upg";
        if (isUpg) btnUpg.classList.add("is-active");
        btnUpg.textContent = "Ул.";
        btnUpg.title = upgObj?.name || "Улучшенное жилище";
        btnUpg.addEventListener("click", () => {
          if (!isUpg) toggleTownBuilding(upgId, true);
        });

        seg.append(btnNone, btnBase, btnUpg);
        row.append(info, seg);
        dwellFrag.appendChild(row);
      }
      els.townDwellingsGrid.appendChild(dwellFrag);
    }

    // 3. Common, Special & Grail
    els.townBuildingsGroups.textContent = "";
    const groupsFrag = document.createDocumentFragment();
    for (let g = 0; g < groups.length; g++) {
      const grp = groups[g];
      const items = grp.items;

      const wrap = document.createElement("div");
      const title = document.createElement("div");
      title.className = "town-bldg-group-title";
      title.textContent = grp.title;
      wrap.appendChild(title);

      const grid = document.createElement("div");
      grid.className = "town-bldg-grid";
      for (let i = 0; i < items.length; i++) {
        const b = items[i];
        const isBuilt = builtSet.has(b.id);
        const isBlocked =
          hasMask &&
          !isBuilt &&
          b.category !== "grail" &&
          (!buildableSet.has(b.id) || dependsOnBlockedShipyard(b));

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "town-bldg-btn";
        if (isBuilt) btn.classList.add("is-built");
        if (b.category === "grail") btn.classList.add("is-grail");
        if (isBlocked) btn.classList.add("is-blocked");
        btn.title = isBlocked
          ? `${b.name} — запрещено правилами карты (нажмите, чтобы включить принудительно)`
          : b.name;

        const chk = document.createElement("span");
        chk.className = "town-bldg-check";
        chk.textContent = isBuilt ? "✓" : "";
        const lbl = document.createElement("span");
        lbl.className = "town-bldg-label";
        lbl.textContent = b.name;
        btn.append(chk, lbl);

        if (isBlocked) {
          const tag = document.createElement("span");
          tag.className = "town-bldg-lock-tag";
          tag.textContent = "карта";
          btn.appendChild(tag);
        }

        btn.addEventListener("click", () => toggleTownBuilding(b.id, !isBuilt));
        grid.appendChild(btn);
      }
      wrap.appendChild(grid);
      groupsFrag.appendChild(wrap);
    }
    els.townBuildingsGroups.appendChild(groupsFrag);
  }

  function renderTownRecruits(town) {
    if (!els.townRecruitsGrid) return;
    els.townRecruitsGrid.textContent = "";
    const recruitsList = town.recruits || [];
    let hasBuiltDwellings = false;
    let hasPositiveRecruits = false;
    for (let i = 0; i < recruitsList.length; i++) {
      const r = recruitsList[i];
      if (r.built) {
        hasBuiltDwellings = true;
        if (r.count > 0) hasPositiveRecruits = true;
      }
    }
    for (let i = 0; i < els.townRecBulkBtns.length; i++) {
      const btn = els.townRecBulkBtns[i];
      btn.disabled = btn.dataset.mult ? !hasPositiveRecruits : !hasBuiltDwellings;
    }

    const frag = document.createDocumentFragment();
    for (let i = 0; i < recruitsList.length; i++) {
      const r = recruitsList[i];
      const card = document.createElement("div");
      card.className = "town-recruit-card";
      if (!r.built) card.classList.add("is-unbuilt");

      const head = document.createElement("div");
      head.className = "town-recruit-head";
      const nm = document.createElement("span");
      nm.className = "town-recruit-name";
      nm.textContent = r.label;
      nm.title = r.label;
      const tier = document.createElement("span");
      tier.className = "town-recruit-tier";
      tier.textContent = `Ур. ${r.tier + 1}${r.upgraded ? " ★" : ""}`;
      head.append(nm, tier);
      card.appendChild(head);

      if (!r.built && r.count === 0) {
        const unbuiltRow = document.createElement("div");
        unbuiltRow.className = "town-recruit-unbuilt-row";
        const hint = document.createElement("span");
        hint.textContent = "Жилище не построено";
        const buildBtn = document.createElement("button");
        buildBtn.type = "button";
        buildBtn.className = "btn btn-secondary btn-sm";
        buildBtn.textContent = "Построить";
        buildBtn.addEventListener("click", () => toggleTownBuilding(30 + r.tier, true));
        unbuiltRow.append(hint, buildBtn);
        card.appendChild(unbuiltRow);
        frag.appendChild(card);
        continue;
      }

      const ctrls = document.createElement("div");
      ctrls.className = "town-recruit-controls";

      const stepper = document.createElement("div");
      stepper.className = "stepper";

      const minusBtn = document.createElement("button");
      minusBtn.type = "button";
      minusBtn.className = "step-btn";
      minusBtn.textContent = "−";
      minusBtn.title = "−1 (Shift+клик: −5)";
      minusBtn.setAttribute("aria-label", `Уменьшить найм ${r.label}`);

      const inp = document.createElement("input");
      inp.type = "text";
      inp.inputMode = "numeric";
      inp.className = "step-input town-rec-input";
      inp.value = String(r.count);
      inp.maxLength = 5;

      const plusOneBtn = document.createElement("button");
      plusOneBtn.type = "button";
      plusOneBtn.className = "step-btn";
      plusOneBtn.textContent = "+";
      plusOneBtn.title = "+1 (Shift+клик: +5)";
      plusOneBtn.setAttribute("aria-label", `Увеличить найм ${r.label}`);

      let committedVal = r.count;
      const commit = (overrideVal = null) => {
        const val = overrideVal !== null ? overrideVal : clampInt(inp.value, committedVal, 0, 32767);
        const clamped = Math.max(0, Math.min(32767, val));
        inp.value = String(clamped);
        if (clamped !== committedVal) {
          committedVal = clamped;
          setTownRecruits({ tier: r.tier, count: clamped });
        }
      };

      minusBtn.addEventListener("click", (e) => {
        const cur = clampInt(inp.value, committedVal, 0, 32767);
        commit(cur - (e.shiftKey ? 5 : 1));
      });
      plusOneBtn.addEventListener("click", (e) => {
        const cur = clampInt(inp.value, committedVal, 0, 32767);
        commit(cur + (e.shiftKey ? 5 : 1));
      });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.isComposing) {
          e.preventDefault();
          commit();
          inp.blur();
        }
      });
      inp.addEventListener("blur", () => commit());

      stepper.append(minusBtn, inp, plusOneBtn);

      const plus20Btn = document.createElement("button");
      plus20Btn.type = "button";
      plus20Btn.className = "quick-pill";
      plus20Btn.textContent = "+20";
      plus20Btn.title = "Добавить 20 существ в найм";
      plus20Btn.addEventListener("click", () => {
        const cur = clampInt(inp.value, committedVal, 0, 32767);
        commit(cur + 20);
      });

      ctrls.append(stepper, plus20Btn);
      card.appendChild(ctrls);
      frag.appendChild(card);
    }
    els.townRecruitsGrid.appendChild(frag);
  }

  function renderTownHeroes(town) {
    if (!els.townGarrisonHeroSlot || !els.townVisitingHeroSlot || !els.townMovableHeroesList) return;

    const occupiedSlots = (town.garrison_hero ? 1 : 0) + (town.visiting_hero ? 1 : 0);
    if (els.townSubBadgeHeroes) {
      els.townSubBadgeHeroes.textContent = `${occupiedSlots}/2`;
    }

    const renderSlot = (container, h) => {
      const card = container.closest(".town-hero-slot-card");
      if (card) card.classList.toggle("is-occupied", Boolean(h));
      container.textContent = "";
      if (!h) {
        const empty = document.createElement("span");
        empty.className = "town-hero-slot-empty";
        empty.textContent = "Свободно";
        container.appendChild(empty);
        return;
      }
      const info = document.createElement("div");
      info.className = "town-hero-slot-info";
      const nm = document.createElement("span");
      nm.className = "town-hero-slot-name";
      nm.textContent = h.name;
      const meta = document.createElement("span");
      meta.className = "town-hero-slot-meta";
      const stacks = h.army_count ? ` · отрядов: ${h.army_count}` : "";
      meta.textContent = `ур. ${h.level || "?"}${stacks}`;
      info.append(nm, meta);
      container.appendChild(info);

      if (h.index !== null && h.index !== undefined) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary btn-sm";
        btn.textContent = "Открыть";
        btn.addEventListener("click", () => {
          disarmAllConfirmations();
          state.selectedHeroIndex = h.index;
          clearHeroDirty();
          updateHeroListSelection();
          renderEditor();
          switchTab("army");
        });
        container.appendChild(btn);
      }
    };

    renderSlot(els.townGarrisonHeroSlot, town.garrison_hero);
    renderSlot(els.townVisitingHeroSlot, town.visiting_hero);

    if (els.townSwapHeroesBtn) {
      els.townSwapHeroesBtn.disabled = !town.garrison_hero && !town.visiting_hero;
    }

    if (els.townMoveSlotHint) {
      if (town.garrison_hero && town.visiting_hero) {
        els.townMoveSlotHint.textContent = "Оба места заняты — поменяйте местами или выведите героя в игре.";
      } else if (town.garrison_hero) {
        els.townMoveSlotHint.textContent = "Гарнизон занят — доступно место у ворот.";
      } else if (town.visiting_hero) {
        els.townMoveSlotHint.textContent = "Ворота заняты — доступно место в гарнизоне.";
      } else {
        els.townMoveSlotHint.textContent = "Оба места свободны.";
      }
    }

    const sameOwnerHeroes = state.heroes.filter((h) => h.owner === town.owner);
    if (els.townHeroSearchWrap) {
      els.townHeroSearchWrap.hidden = sameOwnerHeroes.length < 5;
    }
    const q = els.townHeroSearch ? els.townHeroSearch.value.trim().toLowerCase() : "";
    const filteredHeroes = q
      ? sameOwnerHeroes.filter((h) => (h._nameLower || h.name.toLowerCase()).includes(q))
      : sameOwnerHeroes;

    // Map heroId -> other town name for Recognition over Recall
    const heroTownMap = new Map();
    for (let i = 0; i < state.towns.length; i++) {
      const tw = state.towns[i];
      if (tw.garrison_hero) heroTownMap.set(tw.garrison_hero.id, `гарнизон: ${tw.name}`);
      if (tw.visiting_hero) heroTownMap.set(tw.visiting_hero.id, `у ворот: ${tw.name}`);
    }

    els.townMovableHeroesList.textContent = "";
    if (filteredHeroes.length === 0) {
      const p = document.createElement("p");
      p.className = "section-hint";
      p.textContent = sameOwnerHeroes.length === 0
        ? "У владельца этого замка сейчас нет активных героев."
        : "Герои по запросу не найдены.";
      els.townMovableHeroesList.appendChild(p);
      return;
    }

    const frag = document.createDocumentFragment();
    for (let i = 0; i < filteredHeroes.length; i++) {
      const h = filteredHeroes[i];
      const row = document.createElement("div");
      row.className = "town-movable-hero-row";
      const info = document.createElement("div");
      info.className = "town-movable-hero-info";
      const nm = document.createElement("span");
      nm.className = "town-movable-hero-name";
      nm.textContent = h.name;
      const meta = document.createElement("span");
      meta.className = "town-movable-hero-meta";
      const loc = heroTownMap.get(h.id) || formatHeroCoords(h);
      meta.textContent = `ур. ${h.level} · ${loc}`;
      info.append(nm, meta);

      const actions = document.createElement("div");
      actions.className = "town-movable-hero-actions";

      const isVis = town.visiting_hero?.id === h.id;
      const isGar = town.garrison_hero?.id === h.id;
      const visBusy = Boolean(town.visiting_hero) && !isVis;
      const garBusy = Boolean(town.garrison_hero) && !isGar;

      const visBtn = document.createElement("button");
      visBtn.type = "button";
      visBtn.className = "btn btn-secondary btn-sm";
      visBtn.textContent = isVis ? "У ворот" : "К воротам";
      visBtn.disabled = isVis || visBusy;
      visBtn.title = isVis
        ? "Герой уже стоит у ворот этого замка"
        : visBusy
          ? `У ворот уже стоит ${town.visiting_hero.name}`
          : "Переместить героя к воротам замка";
      visBtn.addEventListener("click", () => moveHeroToTown(h.index, "visiting"));

      const garBtn = document.createElement("button");
      garBtn.type = "button";
      garBtn.className = "btn btn-secondary btn-sm";
      garBtn.textContent = isGar ? "В гарнизоне" : "В гарнизон";
      garBtn.disabled = isGar || garBusy;
      garBtn.title = isGar
        ? "Герой уже находится в гарнизоне этого замка"
        : garBusy
          ? `В гарнизоне уже стоит ${town.garrison_hero.name}`
          : "Поместить героя в гарнизон замка";
      garBtn.addEventListener("click", () => moveHeroToTown(h.index, "garrison"));

      actions.append(visBtn, garBtn);
      row.append(info, actions);
      frag.appendChild(row);
    }
    els.townMovableHeroesList.appendChild(frag);
  }

  function renderTownEditor() {
    updateTownTabBadge();
    if (!els.townSelectorList || !els.townEditorBody) return;

    let ownCount = 0;
    for (let i = 0; i < state.towns.length; i++) {
      if (state.towns[i].is_active_player) ownCount++;
    }
    const hasOwn = ownCount > 0;
    if (els.townOwnerFilter) {
      els.townOwnerFilter.hidden = !hasOwn;
      if (els.townFilterActiveBtn) els.townFilterActiveBtn.textContent = `Мои (${ownCount})`;
      if (els.townFilterAllBtn) els.townFilterAllBtn.textContent = `Все (${state.towns.length})`;
      for (let i = 0; i < els.townOwnerFilterBtns.length; i++) {
        const b = els.townOwnerFilterBtns[i];
        b.classList.toggle("is-active", b.dataset.townFilter === state.townOwnerFilter);
      }
    }

    const list = filteredTowns();
    if (els.townPickerCount) {
      els.townPickerCount.textContent = hasOwn ? "" : `${list.length}`;
    }
    if (!list.some((t) => t.index === state.selectedTownIndex)) {
      state.selectedTownIndex = list[0]?.index ?? null;
    }

    els.townSelectorList.textContent = "";
    const stripFrag = document.createDocumentFragment();
    for (let i = 0; i < list.length; i++) {
      const t = list[i];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "town-chip";
      const isSel = t.index === state.selectedTownIndex;
      if (isSel) btn.classList.add("is-selected");
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", isSel ? "true" : "false");
      const dot = document.createElement("span");
      dot.className = "town-chip-dot";
      dot.style.backgroundColor = t.owner_color || "#8e98ad";
      const townIcon = createGameIcon("towns", t.type, "town-chip-icon");
      const nm = document.createElement("span");
      nm.className = "town-chip-name";
      nm.textContent = t.name;
      const sub = document.createElement("span");
      sub.className = "town-chip-sub";
      sub.textContent = `${t.type_name} · ${t.x},${t.y}`;
      if (townIcon) {
        btn.append(dot, townIcon, nm, sub);
      } else {
        btn.append(dot, nm, sub);
      }
      btn.addEventListener("click", () => {
        if (state.selectedTownIndex !== t.index) {
          state.selectedTownIndex = t.index;
          state.dirtyTownSlot = false;
          state.deferredTownSync = false;
          disarmAllConfirmations();
          renderTownEditor();
        }
      });
      stripFrag.appendChild(btn);
    }
    els.townSelectorList.appendChild(stripFrag);

    const town = currentTown();
    if (els.townEmptyHint) {
      els.townEmptyHint.textContent =
        state.towns.length === 0
          ? "На текущей карте замки не найдены."
          : "Замков не найдено. Переключите фильтр на «Все».";
      els.townEmptyHint.hidden = list.length > 0;
    }
    els.townEditorBody.hidden = !town;
    if (els.revertTownBtn) els.revertTownBtn.disabled = !town;
    if (!town) {
      disarmConfirmation("revert-town");
      applyGamePortrait(els.townHeaderPortrait, "towns", null);
      return;
    }

    if (els.townOwnerStripe) els.townOwnerStripe.style.backgroundColor = town.owner_color || "#8e98ad";
    applyGamePortrait(els.townHeaderPortrait, "towns", town.type);
    if (els.townName) els.townName.textContent = town.name;
    if (els.townTypeBadge) els.townTypeBadge.textContent = town.type_name;
    const zText = town.z === 1 ? " · Подз." : "";
    const buildState = town.built_this_turn ? "стройку сегодня использовали" : "можно строить сегодня";
    if (els.townMetaText) {
      els.townMetaText.textContent = `${town.owner_name} · (${town.x}, ${town.y}${zText}) · Гильдия магов: ур. ${town.mage_level} · ${buildState}`;
    }

    if (els.townResetDailyBtn) {
      els.townResetDailyBtn.disabled = !town.built_this_turn;
      els.townResetDailyBtn.textContent = town.built_this_turn
        ? "Сбросить стройку дня"
        : "Стройка дня свободна";
    }

    const hasManaVortex = town.type === 5 && (town.built_ids || []).includes(21);
    if (els.townManaVortexBtn) {
      els.townManaVortexBtn.hidden = !hasManaVortex;
      els.townManaVortexBtn.disabled = town.mana_vortex_available;
      els.townManaVortexBtn.textContent = town.mana_vortex_available
        ? "Вихрь маны доступен"
        : "Включить Вихрь маны";
    }

    for (let i = 0; i < els.townSubTabBtns.length; i++) {
      const b = els.townSubTabBtns[i];
      const active = b.dataset.townSubtab === state.townSubTab;
      b.classList.toggle("is-active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    }
    if (els.townSubPanelBuildings) els.townSubPanelBuildings.hidden = state.townSubTab !== "buildings";
    if (els.townSubPanelArmy) els.townSubPanelArmy.hidden = state.townSubTab !== "army";
    if (els.townSubPanelHeroes) els.townSubPanelHeroes.hidden = state.townSubTab !== "heroes";

    // Always keep all 3 subtab badges fresh cheaply without rebuilding hidden panels
    updateTownSubTabBadges(town);

    // Render ONLY the currently active Town subtab
    if (state.townSubTab === "buildings") {
      renderTownBuildings(town);
    } else if (state.townSubTab === "army") {
      const hasGarrisonHero = Boolean(town.garrison_hero);
      if (els.townArmyLayout) {
        els.townArmyLayout.classList.toggle("is-hero-guarded", hasGarrisonHero);
      }
      if (hasGarrisonHero && els.townGarrisonHeroNote && els.townGarrisonHeroNoteText) {
        els.townGarrisonHeroNote.hidden = false;
        els.townGarrisonHeroNoteText.textContent = `В гарнизоне стоит герой ${town.garrison_hero.name}. В бою замок защищает его армия, а не эти слоты.`;
        if (els.townGotoGarrisonHeroBtn) {
          els.townGotoGarrisonHeroBtn.hidden = town.garrison_hero.index === null;
        }
      } else if (els.townGarrisonHeroNote) {
        els.townGarrisonHeroNote.hidden = true;
      }
      if (state.dirtyTownSlot) {
        renderTownSlots(town);
        updateTownSlotActionState();
      } else {
        selectTownSlot(state.townSelectedSlot);
      }
      renderTownRecruits(town);
    } else if (state.townSubTab === "heroes") {
      renderTownHeroes(town);
    }
  }

  function toggleTownBuilding(buildingId, built) {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/building", {
          method: "POST",
          body: JSON.stringify({ town_index: town.index, building_id: buildingId, built }),
        });
        applyTownApiResponse(res, built ? "Постройка возведена." : "Постройка удалена.");
      } catch (err) {
        setStatus(`Ошибка постройки: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function buildAllTownBuildings(withGrail) {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/building", {
          method: "POST",
          body: JSON.stringify({
            town_index: town.index,
            mode: withGrail ? "all_with_grail" : "all",
          }),
        });
        applyTownApiResponse(res, "Все постройки возведены.");
      } catch (err) {
        setStatus(`Ошибка застройки замка: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function setTownFlags(flags) {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/flags", {
          method: "POST",
          body: JSON.stringify({ town_index: town.index, ...flags }),
        });
        applyTownApiResponse(res, "Параметры замка обновлены.");
      } catch (err) {
        setStatus(`Ошибка обновления замка: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function applyTownSlot() {
    const town = currentTown();
    if (!town) return Promise.resolve(false);
    const targetTownIndex = town.index;
    const targetSlot = state.townSelectedSlot;
    const targetCreatureId = state.townSelectedCreatureId;
    const count = clampInt(els.townSlotCount?.value || "0", 0, 0, 9999999);
    if (els.townSlotCount) els.townSlotCount.value = String(count);
    if (count <= 0) {
      return clearTownSlot(targetSlot);
    }
    if (targetCreatureId === null || Number.isNaN(targetCreatureId)) {
      setStatus("Выберите существо из списка.", "warn");
      return Promise.resolve(false);
    }
    return enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/slot", {
          method: "POST",
          body: JSON.stringify({
            town_index: targetTownIndex,
            slot: targetSlot,
            creature_id: targetCreatureId,
            count,
          }),
        });
        state.dirtyTownSlot = false;
        applyTownApiResponse(res, "Слот гарнизона обновлён.");
        return true;
      } catch (err) {
        setStatus(`Ошибка гарнизона: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function clearTownSlot(slotIdx = state.townSelectedSlot) {
    const town = currentTown();
    if (!town) return Promise.resolve(false);
    const targetTownIndex = town.index;
    const targetSlot = Math.max(0, Math.min(6, slotIdx));
    return enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/slot", {
          method: "POST",
          body: JSON.stringify({
            town_index: targetTownIndex,
            slot: targetSlot,
            creature_id: -1,
            count: 0,
          }),
        });
        if (state.townSelectedSlot === targetSlot) {
          state.dirtyTownSlot = false;
        }
        applyTownApiResponse(res, "Слот гарнизона очищен.");
        return true;
      } catch (err) {
        setStatus(`Ошибка очистки слота: ${err.message}`, "err");
        return false;
      } finally {
        endMutation();
      }
    });
  }

  function clearAllTownArmy() {
    const town = currentTown();
    if (!town) return;
    const occupiedSlots = [];
    for (let s = 0; s < 7; s++) {
      if (town.army[s]?.id >= 0 && town.army[s]?.count > 0) {
        occupiedSlots.push(s);
      }
    }
    if (occupiedSlots.length === 0) return;
    if (!confirmWithArming("town-clear-army", els.townClearArmyBtn, "Точно очистить?")) {
      return;
    }
    const targetTownIndex = town.index;
    enqueueTownMutation(async () => {
      beginMutation();
      let lastRes = null;
      try {
        for (const s of occupiedSlots) {
          lastRes = await api("/api/town/slot", {
            method: "POST",
            body: JSON.stringify({
              town_index: targetTownIndex,
              slot: s,
              creature_id: -1,
              count: 0,
            }),
          });
        }
        state.dirtyTownSlot = false;
        if (lastRes) applyTownApiResponse(lastRes, "Гарнизон замка очищен.");
      } catch (err) {
        if (lastRes) applyTownApiResponse(lastRes, "Гарнизон очищен частично.");
        setStatus(`Ошибка очистки гарнизона: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function setTownRecruits(payload) {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/recruits", {
          method: "POST",
          body: JSON.stringify({ town_index: town.index, ...payload }),
        });
        applyTownApiResponse(res, "Найм в замке обновлён.");
      } catch (err) {
        setStatus(`Ошибка найма: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function moveHeroToTown(heroIndex, mode) {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/hero/move", {
          method: "POST",
          body: JSON.stringify({ town_index: town.index, hero_index: heroIndex, mode }),
        });
        applyTownApiResponse(res, "Герой перемещён.");
      } catch (err) {
        setStatus(`Ошибка перемещения героя: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function swapTownHeroes() {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/hero/swap", {
          method: "POST",
          body: JSON.stringify({ town_index: town.index }),
        });
        applyTownApiResponse(res, "Герои поменялись местами.");
      } catch (err) {
        setStatus(`Ошибка обмена героев: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  function revertTown() {
    const town = currentTown();
    if (!town) return;
    enqueueTownMutation(async () => {
      beginMutation();
      try {
        const res = await api("/api/town/revert", {
          method: "POST",
          body: JSON.stringify({ town_index: town.index }),
        });
        state.dirtyTownSlot = false;
        applyTownApiResponse(res, "Замок откачен к исходному снимку.");
      } catch (err) {
        setStatus(`Ошибка отката замка: ${err.message}`, "err");
      } finally {
        endMutation();
      }
    });
  }

  // Bind Town Editor events
  els.townOwnerFilterBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      disarmAllConfirmations();
      state.townOwnerFilter = btn.dataset.townFilter;
      state.dirtyTownSlot = false;
      state.deferredTownSync = false;
      renderTownEditor();
    });
  });
  els.townSubTabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      disarmAllConfirmations();
      state.townSubTab = btn.dataset.townSubtab;
      renderTownEditor();
    });
  });
  function computeTownSlotDirty() {
    const town = currentTown();
    const slot = town ? town.army[state.townSelectedSlot] : null;
    if (!slot) return false;
    const isEmpty = slot.id < 0 || slot.count <= 0;
    if (isEmpty) return true;
    return state.townSelectedCreatureId !== slot.id || (els.townSlotCount?.value.trim() ?? "") !== String(slot.count);
  }

  // Delegated click / dblclick handlers for town creature picker
  els.townCreaturePickerList?.addEventListener("click", (e) => {
    const opt = e.target.closest(".picker-option[data-creature-id]");
    if (!opt) return;
    const cid = Number(opt.dataset.creatureId);
    if (Number.isNaN(cid)) return;
    state.townSelectedCreatureId = cid;
    state.dirtyTownSlot = computeTownSlotDirty();
    applyTownPickerSelectionInPlace(false);
    updateTownSelectedCreatureLabel();
    updateTownSlotActionState();
  });
  els.townCreaturePickerList?.addEventListener("dblclick", (e) => {
    const opt = e.target.closest(".picker-option[data-creature-id]");
    if (!opt) return;
    const cid = Number(opt.dataset.creatureId);
    if (Number.isNaN(cid)) return;
    state.townSelectedCreatureId = cid;
    applyTownPickerSelectionInPlace(false);
    updateTownSelectedCreatureLabel();
    applyTownSlot();
  });
  els.revertTownBtn?.addEventListener("click", () => {
    if (!currentTown()) return;
    if (confirmWithArming("revert-town", els.revertTownBtn, "Точно откатить?")) {
      revertTown();
    }
  });
  els.townResetDailyBtn?.addEventListener("click", () => setTownFlags({ built_this_turn: false }));
  els.townManaVortexBtn?.addEventListener("click", () => setTownFlags({ mana_vortex_available: true }));
  els.townBuildAllBtn?.addEventListener("click", () => buildAllTownBuildings(false));
  els.townBuildAllGrailBtn?.addEventListener("click", () => buildAllTownBuildings(true));
  els.townCreatureSearch?.addEventListener("input", () => {
    const town = currentTown();
    const slotCid = town ? town.army[state.townSelectedSlot]?.id : -1;
    const prevCid = state.townSelectedCreatureId;
    renderTownCreaturePicker();
    if (state.townSelectedCreatureId !== null && (state.townSelectedCreatureId !== prevCid || slotCid < 0)) {
      state.dirtyTownSlot = true;
    }
    updateTownSlotActionState();
  });
  els.townCreatureSearch?.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const ids = state.townPicker.matchedIds;
      if (ids.length === 0) return;
      e.preventDefault();
      const curIdx = ids.indexOf(state.townSelectedCreatureId);
      const delta = e.key === "ArrowDown" ? 1 : -1;
      const nextIdx = curIdx < 0 ? 0 : Math.max(0, Math.min(ids.length - 1, curIdx + delta));
      state.townSelectedCreatureId = ids[nextIdx];
      state.dirtyTownSlot = computeTownSlotDirty();
      applyTownPickerSelectionInPlace(true);
      updateTownSelectedCreatureLabel();
      updateTownSlotActionState();
    } else if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      if (els.townSlotCount) {
        els.townSlotCount.focus();
        els.townSlotCount.select();
      }
    }
  });
  els.townHeroSearch?.addEventListener("input", () => {
    const t = currentTown();
    if (t) renderTownHeroes(t);
  });
  els.townApplySlotBtn?.addEventListener("click", applyTownSlot);
  els.townClearSlotBtn?.addEventListener("click", () => clearTownSlot(state.townSelectedSlot));
  els.townClearArmyBtn?.addEventListener("click", clearAllTownArmy);
  els.townSlotCount?.addEventListener("input", () => {
    state.dirtyTownSlot = computeTownSlotDirty();
    updateTownSlotActionState();
  });
  els.townSlotCount?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      applyTownSlot();
    }
  });
  document.querySelectorAll("[data-town-qty-op]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!els.townSlotCount) return;
      const op = btn.dataset.townQtyOp;
      const val = Number.parseInt(btn.dataset.townQtyVal, 10) || 0;
      const cur = clampInt(els.townSlotCount.value, 0, 0, 9999999);
      let next = cur;
      if (op === "add") next = cur + val;
      else if (op === "mul") next = Math.max(1, cur) * val;
      else if (op === "set") next = val;
      els.townSlotCount.value = String(Math.max(0, Math.min(9999999, next)));
      state.dirtyTownSlot = computeTownSlotDirty();
      updateTownSlotActionState();
      els.townSlotCount.focus();
    });
  });
  els.townRecBulkBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.add) setTownRecruits({ bulk_add: Number(btn.dataset.add) });
      else if (btn.dataset.mult) setTownRecruits({ bulk_mult: Number(btn.dataset.mult) });
    });
  });
  els.townSwapHeroesBtn?.addEventListener("click", swapTownHeroes);
  els.townGotoGarrisonHeroBtn?.addEventListener("click", () => {
    const t = currentTown();
    if (t?.garrison_hero && t.garrison_hero.index !== null) {
      disarmAllConfirmations();
      state.selectedHeroIndex = t.garrison_hero.index;
      clearHeroDirty();
      updateHeroListSelection();
      renderEditor();
      switchTab("army");
    }
  });

  // Initial status icon
  els.statusBadge.innerHTML = ICONS.info;

  // SSE lifecycle + auto sync (opened after initial refresh fetch is dispatched)
  let eventSource = null;

  function sendKeepalivePing() {
    state.lastApiTouchAt = Date.now();
    fetch("/api/ping", { method: "POST" }).catch(() => {});
  }

  function triggerLifecycleSync({ fromFocus = false } = {}) {
    if (state.connected) {
      if (state.inFlightMutations === 0 && !state.isRefreshing) {
        syncState({ fromFocus });
      } else {
        if (fromFocus) {
          syncState({ fromFocus: true });
        }
        if (Date.now() - state.lastApiTouchAt >= 1800) {
          sendKeepalivePing();
        }
      }
    } else if (!state.isRefreshing) {
      refreshAll({ silent: true });
    } else if (Date.now() - state.lastApiTouchAt >= 1800) {
      sendKeepalivePing();
    }
  }

  window.addEventListener("pagehide", () => {
    cancelGrailPing();
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    if (navigator.sendBeacon) {
      navigator.sendBeacon("/api/closing", "{}");
    }
  });

  window.addEventListener("focus", () => {
    triggerLifecycleSync({ fromFocus: true });
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      triggerLifecycleSync({ fromFocus: true });
    } else {
      cancelGrailPing();
    }
  });

  setInterval(() => {
    if (document.visibilityState !== "visible") {
      sendKeepalivePing();
      return;
    }
    triggerLifecycleSync({ fromFocus: false });
  }, 2000);

  refreshAll({ startup: true });
  eventSource = typeof EventSource !== "undefined" ? new EventSource("/api/events") : null;
})();
