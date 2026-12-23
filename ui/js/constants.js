/* Shared constants, XP progression table, SVG icons, and sprite atlas specs. */
(() => {
  const MAX_EXPERIENCE = 2000000000;
  const LEVEL_XP_TABLE = (() => {
    const table = [0, 1000, 2000, 3200, 4600, 6200, 8000, 10000, 12200, 14700, 17500, 20600];
    let xp = table[table.length - 1];
    let diff = table[table.length - 1] - table[table.length - 2];
    while (true) {
      diff = Math.trunc(diff * 1.2);
      xp += diff;
      if (xp > MAX_EXPERIENCE) break;
      table.push(xp);
    }
    return table;
  })();
  const MAX_XP_LEVEL = LEVEL_XP_TABLE.length;

  const HERO_TABS = new Set(["army", "skills", "spells", "artifacts"]);
  const TAB_ORDER = ["army", "skills", "spells", "artifacts", "resources", "town", "grail"];

  const TOWN_BLDG_GROUPS = [
    { key: "common", title: "Основные постройки" },
    { key: "special", title: "Особые постройки" },
    { key: "grail", title: "Грааль" },
  ];

  const TOWN_CHAINS = [
    {
      title: "Ратуша и доход",
      ids: [10, 11, 12, 13],
      labels: ["Упр.", "Преф.", "Муниц.", "Капит."],
      allowNone: false,
    },
    {
      title: "Укрепления",
      ids: [7, 8, 9],
      labels: ["Форт", "Цит.", "Замок"],
      allowNone: true,
    },
    {
      title: "Гильдия магов",
      ids: [0, 1, 2, 3, 4],
      labels: ["1", "2", "3", "4", "5"],
      allowNone: true,
    },
  ];

  const BODY_SLOT_GROUPS = [
    { title: "Экипировка", slots: [0, 2, 1, 5, 3, 4, 6, 7, 8] },
    { title: "Разное", slots: [9, 10, 11, 12, 18] },
    { title: "Машины и книга", slots: [13, 14, 15, 16, 17] },
  ];

  const RESOURCE_COLORS = [
    "#b07d4f", // Дерево
    "#9fb0c2", // Ртуть
    "#888e99", // Руда
    "#cfb946", // Сера
    "#d65a72", // Кристаллы
    "#4ab885", // Самоцветы
    "#e2b245", // Золото
  ];

  const SCHOOL_CSS_VAR = {
    earth: "var(--school-earth)",
    water: "var(--school-water)",
    fire: "var(--school-fire)",
    air: "var(--school-air)",
  };

  const SPELL_SCHOOL_LABELS = {
    earth: "Земля",
    water: "Вода",
    fire: "Огонь",
    air: "Воздух",
  };

  const NON_TRANSFERABLE_ARTIFACT_IDS = new Set([0, 3]);
  const WAR_MACHINE_ARTIFACT_IDS = new Set([4, 5, 6, 146]);
  const COMBO_ARTIFACT_IDS = new Set([
    129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 160,
  ]);

  const ICONS = {
    info: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="8" cy="8" r="6"/><path d="M8 7.5v3.5M8 5.25h.01"/></svg>`,
    ok: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.25 8.5l3 3 6.5-6.75"/></svg>`,
    warn: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5L14 13H2L8 2.5z"/><path d="M8 6.5v3M8 11.25h.01"/></svg>`,
    err: `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4.25 4.25l7.5 7.5M11.75 4.25l-7.5 7.5"/></svg>`,
    close: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg>`,
    transfer: `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h10"/><path d="M9 4l4 4-4 4"/></svg>`,
    star: `<svg class="hero-active-star" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 1.5l1.95 4.05 4.45.65-3.2 3.15.75 4.45L8 11.7l-3.95 2.1.75-4.45-3.2-3.15 4.45-.65L8 1.5z"/></svg>`,
  };

  // Classic Heroes III sprite atlas geometry (7 WebP sheets, 0 per-item HTTP requests)
  const ATLAS_SPECS = {
    heroes: { cols: 16, rows: 14, max: 214 },
    creatures: { cols: 16, rows: 10, max: 148 },
    artifacts: { cols: 16, rows: 11, max: 165 },
    spells: { cols: 10, rows: 8, max: 77 },
    skills: { cols: 12, rows: 7, max: 83 },
    resources: { cols: 7, rows: 1, max: 6 },
    towns: { cols: 9, rows: 1, max: 8 },
  };

  function xpForLevel(level) {
    const lvl = Math.max(1, Math.min(MAX_XP_LEVEL, Math.trunc(level)));
    return LEVEL_XP_TABLE[lvl - 1];
  }

  function levelForXp(experience) {
    const xp = Math.max(0, Math.min(MAX_EXPERIENCE, Math.trunc(experience)));
    let lo = 0;
    let hi = LEVEL_XP_TABLE.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (LEVEL_XP_TABLE[mid] <= xp) {
        lo = mid + 1;
      } else {
        hi = mid;
      }
    }
    return Math.max(1, Math.min(MAX_XP_LEVEL, lo));
  }

  window.HotAConstants = {
    MAX_EXPERIENCE,
    LEVEL_XP_TABLE,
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
  };
})();
