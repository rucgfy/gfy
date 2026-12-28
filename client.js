window.__ModuleLoader__.load({
  id: '@local/dsh-aurora-wallpaper',
  factory(require) {
    const React = require('react')
    const h = React.createElement

    const NS = 'dsh-aurora-wallpaper'
    const PREFS_KEY = 'dsh-aurora-wallpaper.prefs.v2'
    const LEGACY_KEY = 'dsh-aurora-wallpaper.mode.v1'
    const THEME_SOURCE = '@local/dsh-aurora-wallpaper'
    const LIGHT_STYLES = ['mist', 'blush', 'mint']
    const DARK_STYLES = ['aurora', 'stars', 'nebula', 'fireflies']
    const MOTIONS = ['flow', 'still']
    const SPEED_MIN = 1
    const SPEED_MAX = 10
    const SPEED_SCALE = 5
    const DEFAULT_PREFS = { light: 'mist', dark: 'aurora', motion: 'flow', speed: 5 }

    const DICT = {
      zh: {
        'setting.title': '界面壁纸',
        'setting.description': '为浅色和深色主题分别挑选壁纸，并调整动效。浅色、深色主题各自记住自己的选择。',
        'group.light': '浅色主题',
        'group.dark': '深色主题',
        'group.motion': '动效',
        'motion.flow': '流动',
        'motion.still': '静止',
        'motion.speed': '速度',
        'motion.slow': '慢',
        'motion.fast': '快',
        'motion.reducedHint': '系统已开启「减少动态效果」，壁纸动画将保持静止。',
        'current': '当前主题',
        'mode.aurora': '极光',
        'mode.stars': '星屑',
        'mode.mist': '晨雾',
        'mode.blush': '暖霞',
        'mode.mint': '薄荷',
        'mode.nebula': '星云',
        'mode.fireflies': '流萤',
        'mode.off': '关闭',
      },
      en: {
        'setting.title': 'Interface wallpaper',
        'setting.description': 'Pick a wallpaper for light and dark themes separately, and adjust its motion. Each theme remembers its own choice.',
        'group.light': 'Light theme',
        'group.dark': 'Dark theme',
        'group.motion': 'Motion',
        'motion.flow': 'Flowing',
        'motion.still': 'Still',
        'motion.speed': 'Speed',
        'motion.slow': 'Slow',
        'motion.fast': 'Fast',
        'motion.reducedHint': 'Reduced motion is on in your system, so the wallpaper stays still.',
        'current': 'Active',
        'mode.aurora': 'Aurora',
        'mode.stars': 'Stardust',
        'mode.mist': 'Morning mist',
        'mode.blush': 'Apricot glow',
        'mode.mint': 'Mint breeze',
        'mode.nebula': 'Nebula',
        'mode.fireflies': 'Fireflies',
        'mode.off': 'Off',
      },
    }

    // Translucent surfaces let the wallpaper show through the shipped layers:
    // frame (sidebar fill) > center column (bg-base) > conversation root (bg-base).
    const GLASS_TOKENS = {
      '--dsw-alias-bg-base': {
        light: 'rgb(250 252 255 / 0.36)',
        dark: 'rgb(8 13 26 / 0.30)',
      },
      '--dsw-specific-sidebar-fill': {
        light: 'rgb(247 251 255 / 0.28)',
        dark: 'rgb(8 13 26 / 0.22)',
      },
    }

    function normalizePrefs(raw) {
      const next = { ...DEFAULT_PREFS }
      if (raw && typeof raw === 'object') {
        if (raw.light === 'off' || LIGHT_STYLES.includes(raw.light)) next.light = raw.light
        if (raw.dark === 'off' || DARK_STYLES.includes(raw.dark)) next.dark = raw.dark
        if (MOTIONS.includes(raw.motion)) next.motion = raw.motion
        const speed = Number(raw.speed)
        if (Number.isFinite(speed)) next.speed = Math.min(SPEED_MAX, Math.max(SPEED_MIN, Math.round(speed)))
      }
      return next
    }

    function loadPrefs() {
      try {
        const raw = window.localStorage.getItem(PREFS_KEY)
        if (raw !== null) return normalizePrefs(JSON.parse(raw))
        const legacy = window.localStorage.getItem(LEGACY_KEY)
        if (legacy === 'off') return { ...DEFAULT_PREFS, light: 'off', dark: 'off' }
        if (legacy === 'stars') return { ...DEFAULT_PREFS, dark: 'stars' }
      } catch (error) { /* storage may be unavailable; keep the default */ }
      return { ...DEFAULT_PREFS }
    }

    const state = { prefs: loadPrefs() }
    const listeners = new Set()

    function notify() {
      for (const listener of Array.from(listeners)) listener()
    }

    function updatePrefs(patch) {
      const next = normalizePrefs({ ...state.prefs, ...patch })
      if (JSON.stringify(next) === JSON.stringify(state.prefs)) return
      state.prefs = next
      try { window.localStorage.setItem(PREFS_KEY, JSON.stringify(next)) } catch (error) { /* preference stays for this page */ }
      notify()
    }

    function usePrefs() {
      const [, refresh] = React.useReducer((n) => n + 1, 0)
      React.useEffect(() => {
        listeners.add(refresh)
        return () => { listeners.delete(refresh) }
      }, [])
      return state.prefs
    }

    /** Deterministic scattered star dots for one background-image list. */
    function starDots(count, seed, rgb, lowAlpha, alphaSpan, sizeScale) {
      let value = seed >>> 0
      const random = () => {
        value = (Math.imul(value, 1664525) + 1013904223) >>> 0
        return value / 4294967296
      }
      const dots = []
      for (let i = 0; i < count; i++) {
        const x = (random() * 100).toFixed(2)
        const y = (random() * 100).toFixed(2)
        const core = ((0.3 + random() * 0.8) * sizeScale).toFixed(2)
        const halo = ((Number(core) * 2.2) + 0.25).toFixed(2)
        const alpha = (lowAlpha + random() * alphaSpan).toFixed(2)
        dots.push(`radial-gradient(circle at ${x}% ${y}%, rgba(${rgb}, ${alpha}) 0 ${core}px, rgba(${rgb}, 0) ${halo}px)`)
      }
      return dots.join(',\n    ')
    }

    /** Warm drifting points with a soft halo for the Fireflies wallpaper. */
    function fireflyDots(count, seed) {
      let value = seed >>> 0
      const random = () => {
        value = (Math.imul(value, 1664525) + 1013904223) >>> 0
        return value / 4294967296
      }
      const dots = []
      for (let i = 0; i < count; i++) {
        const x = (random() * 100).toFixed(2)
        const y = (random() * 100).toFixed(2)
        const core = (0.5 + random() * 1.2).toFixed(2)
        const mid = (Number(core) * 2.3).toFixed(2)
        const halo = (5 + random() * 8).toFixed(2)
        const alpha = (0.5 + random() * 0.4).toFixed(2)
        dots.push(`radial-gradient(circle at ${x}% ${y}%, rgba(244, 255, 190, ${alpha}) 0 ${core}px, rgba(206, 255, 125, 0.32) ${mid}px, rgba(180, 255, 110, 0.06) ${halo}px, rgba(180, 255, 110, 0) ${(Number(halo) + 2).toFixed(2)}px)`)
      }
      return dots.join(',\n    ')
    }

    const AURORA_STARS = starDots(26, 11011, '222, 234, 255', 0.2, 0.5, 1)
    const DUST_STARS = starDots(64, 20261223, '235, 240, 255', 0.22, 0.62, 1.15)
    const DUST_TWINKLE = starDots(16, 98765, '205, 225, 255', 0.35, 0.6, 1.4)
    const NEBULA_STARS = starDots(40, 55102, '235, 225, 255', 0.18, 0.55, 1.1)
    const FIREFLY_DOTS = fireflyDots(18, 52779)

    const CSS_TEXT = `
/* DeepSeek Harness wallpaper plugin: @local/dsh-aurora-wallpaper */

html[data-dsh-wallpaper] body::before,
html[data-dsh-wallpaper] body::after {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background-repeat: no-repeat;
  background-size: 100% 100%;
}
html[data-dsh-wallpaper] body::before { z-index: -2; }
html[data-dsh-wallpaper] body::after { z-index: -1; }

/* ---------- Dark-theme wallpapers ---------- */

/* Aurora */
html[data-dsh-wallpaper="aurora"] body::before {
  background-image:
    ${AURORA_STARS},
    radial-gradient(70% 60% at 80% 8%, rgba(106, 95, 255, 0.22), transparent 70%),
    radial-gradient(60% 55% at 8% 86%, rgba(32, 192, 164, 0.16), transparent 72%),
    linear-gradient(160deg, #03050c 0%, #061021 45%, #03050c 100%);
  animation:
    dsha-breathe calc(12s / var(--dsha-speed, 1)) ease-in-out infinite alternate,
    dsha-sky-drift calc(32s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform, opacity;
}
html[data-dsh-wallpaper="aurora"] body::after {
  inset: -24vmax;
  background-image:
    linear-gradient(118deg, transparent 16%, rgba(95, 252, 220, 0.10) 24%, rgba(82, 196, 255, 0.06) 32%, transparent 44%),
    linear-gradient(70deg, transparent 54%, rgba(162, 120, 255, 0.10) 62%, rgba(210, 150, 255, 0.05) 69%, transparent 79%),
    radial-gradient(48% 82% at 26% 42%, rgba(76, 245, 209, 0.22) 0%, rgba(76, 245, 209, 0.07) 40%, transparent 70%),
    radial-gradient(44% 76% at 72% 34%, rgba(134, 108, 255, 0.27) 0%, rgba(134, 108, 255, 0.08) 42%, transparent 72%),
    radial-gradient(56% 72% at 52% 86%, rgba(44, 138, 255, 0.20) 0%, rgba(44, 138, 255, 0.05) 45%, transparent 70%);
  filter: blur(28px) saturate(115%);
  animation: dsha-aurora-flow calc(26s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform;
}

/* Stardust */
html[data-dsh-wallpaper="stars"] body::before {
  background-image:
    ${DUST_STARS},
    linear-gradient(122deg, transparent 33%, rgba(113, 127, 255, 0.10) 44%, rgba(204, 220, 255, 0.14) 50%, rgba(113, 127, 255, 0.06) 57%, transparent 68%),
    radial-gradient(52% 60% at 72% 20%, rgba(100, 88, 245, 0.20), transparent 70%),
    radial-gradient(46% 52% at 20% 78%, rgba(38, 126, 235, 0.16), transparent 72%),
    linear-gradient(158deg, #02040b 0%, #060c1b 52%, #03050b 100%);
  animation: dsha-sky-drift calc(30s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform;
}
html[data-dsh-wallpaper="stars"] body::after {
  background-image:
    ${DUST_TWINKLE},
    radial-gradient(58% 48% at 75% 22%, rgba(134, 110, 255, 0.14), transparent 70%),
    radial-gradient(52% 44% at 22% 76%, rgba(66, 153, 255, 0.12), transparent 70%);
  animation:
    dsha-sky-drift calc(30s / var(--dsha-speed, 1)) ease-in-out infinite alternate,
    dsha-twinkle calc(4.5s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform, opacity;
}

/* Nebula */
html[data-dsh-wallpaper="nebula"] body::before {
  background-image:
    ${NEBULA_STARS},
    radial-gradient(60% 55% at 80% 25%, rgba(255, 74, 179, 0.20), transparent 70%),
    radial-gradient(55% 52% at 22% 70%, rgba(100, 77, 255, 0.24), transparent 72%),
    radial-gradient(50% 45% at 50% 95%, rgba(41, 183, 255, 0.16), transparent 70%),
    linear-gradient(160deg, #05030e 0%, #0c071b 50%, #05040c 100%);
  animation: dsha-breathe calc(14s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
}
html[data-dsh-wallpaper="nebula"] body::after {
  inset: -24vmax;
  background-image:
    radial-gradient(22% 15% at 60% 36%, rgba(255, 203, 255, 0.28), transparent 70%),
    radial-gradient(32% 20% at 58% 42%, rgba(174, 108, 255, 0.28), transparent 70%),
    radial-gradient(26% 18% at 62% 48%, rgba(86, 190, 255, 0.22), transparent 70%),
    conic-gradient(from 200deg at 60% 42%, transparent 0deg, rgba(255, 94, 202, 0.10) 60deg, transparent 120deg, rgba(89, 130, 255, 0.14) 190deg, transparent 260deg);
  filter: blur(22px) saturate(120%);
  animation: dsha-nebula-swirl calc(28s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform;
}

/* Fireflies */
html[data-dsh-wallpaper="fireflies"] body::before {
  background-image:
    radial-gradient(65% 60% at 20% 85%, rgba(16, 55, 42, 0.80), transparent 70%),
    radial-gradient(50% 50% at 82% 20%, rgba(23, 52, 47, 0.60), transparent 70%),
    radial-gradient(circle 16vmax at 82% 16%, rgba(149, 196, 169, 0.12) 0%, transparent 70%),
    linear-gradient(160deg, #020806 0%, #04120f 50%, #020705 100%);
  animation: dsha-breathe calc(12s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
}
html[data-dsh-wallpaper="fireflies"] body::after {
  inset: -18vmax;
  background-image:
    ${FIREFLY_DOTS},
    radial-gradient(34% 30% at 70% 70%, rgba(188, 255, 120, 0.06), transparent 70%);
  animation:
    dsha-firefly-float calc(18s / var(--dsha-speed, 1)) ease-in-out infinite alternate,
    dsha-twinkle calc(4s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform, opacity;
}

/* ---------- Light-theme wallpapers ---------- */

/* Morning mist */
html[data-dsh-wallpaper="mist"] body::before {
  background-image:
    radial-gradient(50% 70% at 82% 4%, rgba(130, 199, 255, 0.72), transparent 70%),
    radial-gradient(44% 62% at 6% 96%, rgba(116, 222, 196, 0.62), transparent 72%),
    radial-gradient(42% 52% at 44% 48%, rgba(255, 255, 255, 0.55), transparent 70%),
    linear-gradient(158deg, #f1faff 0%, #d7eefc 45%, #e1f8f2 100%);
  animation: dsha-breathe calc(12s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
}
html[data-dsh-wallpaper="mist"] body::after {
  inset: -20vmax;
  background-image:
    radial-gradient(36% 24% at 25% 55%, rgba(255, 255, 255, 0.86), transparent 70%),
    radial-gradient(40% 30% at 72% 38%, rgba(255, 255, 255, 0.78), transparent 72%),
    radial-gradient(44% 34% at 50% 86%, rgba(212, 238, 255, 0.68), transparent 70%);
  filter: blur(22px);
  animation: dsha-aurora-flow calc(28s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform;
}

/* Apricot glow */
html[data-dsh-wallpaper="blush"] body::before {
  background-image:
    radial-gradient(circle 18vmax at 80% 16%, rgba(255, 240, 168, 0.95) 0%, rgba(255, 215, 142, 0.46) 32%, transparent 70%),
    radial-gradient(60% 62% at 80% 18%, rgba(255, 193, 143, 0.68), transparent 72%),
    radial-gradient(46% 52% at 10% 78%, rgba(255, 166, 194, 0.48), transparent 72%),
    radial-gradient(50% 42% at 48% 100%, rgba(255, 237, 213, 0.70), transparent 70%),
    linear-gradient(155deg, #fff5e8 0%, #ffdfc8 48%, #ffeaf1 100%);
  animation: dsha-breathe calc(12s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
}
html[data-dsh-wallpaper="blush"] body::after {
  inset: -20vmax;
  background-image:
    radial-gradient(38% 26% at 30% 50%, rgba(255, 255, 255, 0.74), transparent 70%),
    radial-gradient(42% 28% at 72% 34%, rgba(255, 245, 230, 0.58), transparent 70%),
    linear-gradient(112deg, transparent 18%, rgba(255, 190, 145, 0.28) 35%, rgba(255, 232, 200, 0.26) 45%, transparent 60%);
  filter: blur(26px);
  animation: dsha-drift-reverse calc(26s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform;
}

/* Mint breeze */
html[data-dsh-wallpaper="mint"] body::before {
  background-image:
    radial-gradient(46% 54% at 16% 20%, rgba(88, 224, 174, 0.62), transparent 70%),
    radial-gradient(48% 52% at 86% 72%, rgba(107, 191, 255, 0.55), transparent 72%),
    linear-gradient(160deg, #eefcf5 0%, #cdf5e0 48%, #dbf1ff 100%);
  animation: dsha-breathe calc(12s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
}
html[data-dsh-wallpaper="mint"] body::after {
  inset: -20vmax;
  background-image:
    linear-gradient(115deg, transparent 12%, rgba(106, 228, 180, 0.42) 26%, rgba(255, 255, 255, 0.5) 34%, transparent 46%),
    linear-gradient(115deg, transparent 54%, rgba(118, 204, 255, 0.30) 66%, rgba(255, 255, 255, 0.38) 72%, transparent 82%),
    radial-gradient(40% 34% at 70% 82%, rgba(140, 240, 195, 0.55), transparent 70%);
  filter: blur(20px);
  animation: dsha-aurora-flow calc(26s / var(--dsha-speed, 1)) ease-in-out infinite alternate;
  will-change: transform;
}

@keyframes dsha-breathe {
  from { opacity: 0.86; }
  to { opacity: 1; }
}
@keyframes dsha-aurora-flow {
  0% { transform: translate3d(-3%, -2%, 0) rotate(-1.8deg) scale(1.03); }
  50% { transform: translate3d(1.5%, 1.8%, 0) rotate(0.8deg) scale(1.1); }
  100% { transform: translate3d(2.8%, -1%, 0) rotate(2.2deg) scale(1.05); }
}
@keyframes dsha-drift-reverse {
  0% { transform: translate3d(2.5%, 1.5%, 0) rotate(1.5deg) scale(1.04); }
  50% { transform: translate3d(-1.2%, 2%, 0) rotate(0.2deg) scale(1.1); }
  100% { transform: translate3d(-2.5%, -1.2%, 0) rotate(-1.6deg) scale(1.05); }
}
@keyframes dsha-sky-drift {
  0% { transform: translate3d(-1.8%, -1.2%, 0) scale(1.06); }
  50% { transform: translate3d(0.6%, 1.4%, 0) scale(1.1); }
  100% { transform: translate3d(1.8%, 0.4%, 0) scale(1.07); }
}
@keyframes dsha-twinkle {
  from { opacity: 0.5; }
  to { opacity: 1; }
}
@keyframes dsha-nebula-swirl {
  0% { transform: translate3d(-2%, 1%, 0) rotate(-3deg) scale(1.06); }
  50% { transform: translate3d(1%, -1%, 0) rotate(2deg) scale(1.12); }
  100% { transform: translate3d(2%, 2%, 0) rotate(6deg) scale(1.07); }
}
@keyframes dsha-firefly-float {
  0% { transform: translate3d(-2%, 1.5%, 0); }
  100% { transform: translate3d(2%, -2%, 0); }
}

html[data-dsh-wallpaper-motion="still"] body::before,
html[data-dsh-wallpaper-motion="still"] body::after {
  animation: none !important;
}
@media (prefers-reduced-motion: reduce) {
  html[data-dsh-wallpaper] body::before,
  html[data-dsh-wallpaper] body::after {
    animation: none !important;
  }
}
@media (forced-colors: active) {
  html[data-dsh-wallpaper] body::before,
  html[data-dsh-wallpaper] body::after {
    display: none;
  }
}

/* General Settings → Preferences → Interface wallpaper */
.dsha-settings-row {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  padding: 16px 0;
  border-bottom: 0.5px solid var(--dsw-alias-border-l2);
}
.dsha-settings-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.dsha-settings-title {
  color: var(--dsw-alias-label-primary);
  font-size: 14px;
  line-height: 20px;
}
.dsha-settings-description {
  color: var(--dsw-alias-label-secondary);
  font-size: 12px;
  line-height: 18px;
}
.dsha-picker {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.dsha-field {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 8px 14px;
  min-width: 0;
}
.dsha-field-label {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 68px;
  padding-top: 4px;
  color: var(--dsw-alias-label-secondary);
  font-size: 12px;
  line-height: 18px;
}
.dsha-current {
  padding: 0 6px;
  border-radius: 999px;
  background: var(--dsw-alias-interactive-bg-hover);
  color: var(--dsw-alias-label-tertiary);
  font-size: 10px;
  line-height: 16px;
}
.dsha-choices {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.dsha-choice {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  box-sizing: border-box;
  min-height: 28px;
  padding: 3px 12px 3px 9px;
  border: 0.5px solid var(--dsw-alias-border-l2);
  border-radius: 999px;
  background: var(--dsw-alias-bg-module-platform);
  color: var(--dsw-alias-label-secondary);
  font: inherit;
  font-size: 12px;
  line-height: 20px;
  white-space: nowrap;
  cursor: pointer;
}
.dsha-choice-plain {
  padding-left: 12px;
}
.dsha-choice:hover {
  color: var(--dsw-alias-label-primary);
  background: var(--dsw-alias-interactive-bg-hover);
}
.dsha-choice[aria-pressed="true"] {
  color: var(--dsw-alias-label-primary);
  border-color: var(--dsw-alias-appearance-selected-border);
  background: var(--dsw-alias-appearance-selected-fill);
  box-shadow: inset 0 0 0 0.5px var(--dsw-alias-appearance-selected-border);
}
.dsha-choice:focus-visible {
  outline: 2px solid var(--dsw-alias-brand-primary);
  outline-offset: 2px;
}
.dsha-choice-dot {
  width: 10px;
  height: 10px;
  flex: none;
  border-radius: 50%;
}
.dsha-choice[data-wallpaper-choice="aurora"] .dsha-choice-dot {
  background: linear-gradient(135deg, #5eead4 0%, #60a5fa 50%, #a78bfa 100%);
}
.dsha-choice[data-wallpaper-choice="stars"] .dsha-choice-dot {
  background: radial-gradient(circle at 35% 35%, #ffffff 0 1px, transparent 1.3px), #1e1b4b;
  box-shadow: inset 0 0 0 0.5px rgba(165, 180, 252, 0.5);
}
.dsha-choice[data-wallpaper-choice="mist"] .dsha-choice-dot {
  background: linear-gradient(135deg, #d9f3ff 0%, #b4dcf7 55%, #b6ead9 100%);
}
.dsha-choice[data-wallpaper-choice="blush"] .dsha-choice-dot {
  background: linear-gradient(135deg, #ffe9c9 0%, #ffc3a1 55%, #ffb3c7 100%);
}
.dsha-choice[data-wallpaper-choice="mint"] .dsha-choice-dot {
  background: linear-gradient(135deg, #bdf4d5 0%, #86e4bb 55%, #9ed9ff 100%);
}
.dsha-choice[data-wallpaper-choice="nebula"] .dsha-choice-dot {
  background: radial-gradient(circle at 35% 35%, #ffd0f5 0 1.2px, transparent 1.5px), linear-gradient(135deg, #2c1b63 0%, #b249d9 55%, #4a7dff 100%);
}
.dsha-choice[data-wallpaper-choice="fireflies"] .dsha-choice-dot {
  background: radial-gradient(circle at 60% 40%, #f5ffb9 0 1.4px, transparent 2px), #102a20;
  box-shadow: inset 0 0 0 0.5px rgba(190, 255, 140, 0.35);
}
.dsha-choice[data-wallpaper-choice="off"] .dsha-choice-dot {
  background: transparent;
  box-shadow: inset 0 0 0 1.5px var(--dsw-alias-border-l4);
}
.dsha-speed-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 10px;
  min-width: 0;
}
.dsha-speed-row .dsha-field-label {
  padding-top: 0;
}
.dsha-speed-edge {
  color: var(--dsw-alias-label-tertiary);
  font-size: 11px;
  line-height: 18px;
}
.dsha-slider {
  width: clamp(110px, 26vw, 220px);
  height: 18px;
  margin: 0;
  padding: 0;
  accent-color: var(--dsw-alias-brand-primary);
  cursor: pointer;
}
.dsha-speed-value {
  min-width: 38px;
  color: var(--dsw-alias-label-secondary);
  font-size: 12px;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
}
.dsha-motion-note {
  color: var(--dsw-alias-label-tertiary);
  font-size: 12px;
  line-height: 18px;
}
`

    function WallpaperLayer(props) {
      const prefs = usePrefs()
      const colorScheme = props.useTheme((snapshot) => snapshot.active.colorScheme)
      const chosen = colorScheme === 'dark' ? prefs.dark : prefs.light
      const activeStyle = chosen === 'off' ? null : chosen

      React.useEffect(() => {
        const root = document.documentElement
        if (activeStyle === null) {
          delete root.dataset.dshWallpaper
          delete root.dataset.dshWallpaperMotion
          root.style.removeProperty('--dsha-speed')
          return undefined
        }
        root.dataset.dshWallpaper = activeStyle
        root.dataset.dshWallpaperMotion = prefs.motion
        root.style.setProperty('--dsha-speed', String(prefs.speed / SPEED_SCALE))
        const release = ctx.theme.overrideTokens(THEME_SOURCE, GLASS_TOKENS)
        return () => {
          release()
          if (root.dataset.dshWallpaper === activeStyle) delete root.dataset.dshWallpaper
          if (root.dataset.dshWallpaperMotion === prefs.motion) delete root.dataset.dshWallpaperMotion
          root.style.removeProperty('--dsha-speed')
        }
      }, [activeStyle, prefs.motion, prefs.speed])

      return h('style', { 'data-dsh-wallpaper-style': '' }, CSS_TEXT)
    }

    function ChoiceButton({ optionId, selected, onSelect, plain, labelKey = 'mode', t }) {
      return h('button', {
        type: 'button',
        className: plain ? 'dsha-choice dsha-choice-plain' : 'dsha-choice',
        'data-wallpaper-choice': optionId,
        'aria-pressed': selected,
        onClick: onSelect,
      },
      plain ? null : h('span', { className: 'dsha-choice-dot', 'aria-hidden': true }),
      t(labelKey + '.' + optionId))
    }

    function WallpaperSettingsRow(props) {
      const prefs = usePrefs()
      const t = props.t
      const colorScheme = props.useTheme((snapshot) => snapshot.active.colorScheme)
      const reducedMotion = props.useMediaQuery('(prefers-reduced-motion: reduce)')
      const styleGroup = (groupKey, scheme, options) => h('div', { className: 'dsha-field' },
        h('span', { className: 'dsha-field-label' },
          t(groupKey),
          colorScheme === scheme ? h('span', { className: 'dsha-current' }, t('current')) : null),
        h('div', { className: 'dsha-choices', role: 'group', 'aria-label': t(groupKey) },
          options.map((optionId) => h(ChoiceButton, {
            key: optionId,
            optionId,
            selected: prefs[scheme] === optionId,
            onSelect: () => { updatePrefs({ [scheme]: optionId }) },
            t,
          })),
          h(ChoiceButton, {
            key: 'off',
            optionId: 'off',
            selected: prefs[scheme] === 'off',
            onSelect: () => { updatePrefs({ [scheme]: 'off' }) },
            t,
          })))

      return h('div', { className: 'dsha-settings-row' },
        h('div', { className: 'dsha-settings-head' },
          h('div', { className: 'dsha-settings-title' }, t('setting.title')),
          h('div', { className: 'dsha-settings-description' }, t('setting.description')),
        ),
        h('div', { className: 'dsha-picker' },
          styleGroup('group.light', 'light', LIGHT_STYLES),
          styleGroup('group.dark', 'dark', DARK_STYLES),
        ),
        h('div', { className: 'dsha-picker' },
          h('div', { className: 'dsha-field' },
            h('span', { className: 'dsha-field-label' }, t('group.motion')),
            h('div', { className: 'dsha-choices', role: 'group', 'aria-label': t('group.motion') },
              MOTIONS.map((motionId) => h(ChoiceButton, {
                key: motionId,
                optionId: motionId,
                selected: prefs.motion === motionId,
                onSelect: () => { updatePrefs({ motion: motionId }) },
                plain: true,
                labelKey: 'motion',
                t,
              })),
            ),
          ),
          prefs.motion === 'flow' && !reducedMotion ? h('div', { className: 'dsha-speed-row' },
            h('label', { className: 'dsha-field-label', htmlFor: 'dsha-speed-slider' }, t('motion.speed')),
            h('span', { className: 'dsha-speed-edge', 'aria-hidden': true }, t('motion.slow')),
            h('input', {
              id: 'dsha-speed-slider',
              className: 'dsha-slider',
              type: 'range',
              min: SPEED_MIN,
              max: SPEED_MAX,
              step: 1,
              value: prefs.speed,
              'aria-label': t('motion.speed'),
              'aria-valuetext': `${(prefs.speed / SPEED_SCALE).toFixed(1)}×`,
              onChange: (event) => { updatePrefs({ speed: Number(event.target.value) }) },
            }),
            h('span', { className: 'dsha-speed-edge', 'aria-hidden': true }, t('motion.fast')),
            h('output', { className: 'dsha-speed-value', htmlFor: 'dsha-speed-slider' }, `${(prefs.speed / SPEED_SCALE).toFixed(1)}×`),
          ) : null,
          reducedMotion ? h('div', { className: 'dsha-motion-note' }, t('motion.reducedHint')) : null,
        ),
      )
    }

    let ctx

    return {
      inject: ['slots', 'locale', 'theme'],
      apply(context) {
        ctx = context

        ctx.effect(() => ctx.locale.register(NS, DICT), 'aurora-wallpaper: locale dictionary')

        ctx.slots.inject('shell.overlay', () => ctx.slots.register({
          name: 'shell.overlay',
          id: 'aurora-wallpaper.layer',
          order: 1000,
          locale: NS,
        }, WallpaperLayer))

        ctx.slots.inject('settings.general.item', () => ctx.slots.register({
          name: 'settings.general.item',
          id: 'aurora-wallpaper',
          order: 12,
          locale: NS,
        }, WallpaperSettingsRow))
      },
    }
  },
})
