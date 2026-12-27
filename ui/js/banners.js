/** Theme-reactive inline SVG artwork for all GameEdit section hero banners. */

let _uidSeq = 0;

function resolveBannerKey(bannerOrPath) {
  const raw = String(bannerOrPath || "").trim().toLowerCase();
  if (!raw) return "converter";
  const match = raw.match(/([a-z0-9_-]+)\.svg$/);
  return match ? match[1] : raw;
}

export function renderBannerSvg(bannerOrPath, extraClass = "section-hero-bg") {
  const key = resolveBannerKey(bannerOrPath);
  const uid = `b${++_uidSeq}`;

  switch (key) {
    case "fps_overlay":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="55%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="920" cy="130" r="360" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.38"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <path d="M460 185 L540 185 L575 152 L610 176 L645 96 L685 168 L725 128 L765 164 L805 84 L850 160 L900 142 L960 142 L1140 142" style="stroke:var(--accent)" stroke-opacity="0.62" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
          <g transform="translate(860 44)">
            <rect x="0" y="0" width="230" height="168" rx="14" style="fill:var(--banner-panel-fill);stroke:var(--accent)" stroke-opacity="0.7" stroke-width="2"/>
            <rect x="18" y="22" width="64" height="12" rx="4" style="fill:var(--accent)" fill-opacity="0.85"/>
            <rect x="132" y="22" width="78" height="12" rx="4" style="fill:var(--banner-dot-core)" fill-opacity="0.9"/>
            <rect x="18" y="50" width="52" height="10" rx="4" style="fill:var(--accent-secondary)" fill-opacity="0.7"/>
            <rect x="116" y="50" width="94" height="10" rx="4" style="fill:var(--accent-secondary)" fill-opacity="0.45"/>
            <rect x="18" y="76" width="52" height="10" rx="4" style="fill:var(--accent)" fill-opacity="0.55"/>
            <rect x="136" y="76" width="74" height="10" rx="4" style="fill:var(--accent)" fill-opacity="0.35"/>
            <path d="M18 144 L48 134 L78 138 L108 118 L138 126 L168 112 L210 120" style="stroke:var(--accent)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
          </g>
        </svg>
      `;

    case "game_watcher":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="55%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="930" cy="130" r="340" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.36"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g transform="translate(930 130)">
            <circle r="112" style="stroke:var(--accent-secondary)" stroke-opacity="0.32" stroke-width="1.8" stroke-dasharray="10 8"/>
            <circle r="76" style="stroke:var(--accent)" stroke-opacity="0.52" stroke-width="2"/>
            <circle r="40" style="stroke:var(--accent)" stroke-opacity="0.8" stroke-width="2"/>
            <line x1="-120" y1="0" x2="120" y2="0" style="stroke:var(--accent)" stroke-opacity="0.22" stroke-width="1.5"/>
            <line x1="0" y1="-120" x2="0" y2="120" style="stroke:var(--accent)" stroke-opacity="0.22" stroke-width="1.5"/>
            <path d="M0 0 L78 -78 A110 110 0 0 1 110 0 Z" style="fill:var(--accent)" fill-opacity="0.16"/>
            <line x1="0" y1="0" x2="78" y2="-78" style="stroke:var(--accent)" stroke-width="2.5" stroke-linecap="round"/>
            <circle cx="52" cy="-34" r="5" style="fill:var(--accent)"/>
            <circle cx="-38" cy="46" r="4" style="fill:var(--accent-secondary)"/>
            <circle r="4" style="fill:var(--banner-dot-core)"/>
          </g>
        </svg>
      `;

    case "mouse_lab":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="55%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="930" cy="130" r="340" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.35"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <path d="M470 170 L560 170 L590 120 L630 200 L675 82 L715 170 L780 170 L810 135 L845 170 L1140 170" style="stroke:var(--accent)" stroke-opacity="0.55" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
          <g transform="translate(885 45)">
            <rect x="0" y="0" width="96" height="168" rx="48" style="fill:var(--banner-panel-fill);stroke:var(--accent)" stroke-width="2.5"/>
            <line x1="48" y1="0" x2="48" y2="66" style="stroke:var(--accent-secondary)" stroke-opacity="0.65" stroke-width="2"/>
            <rect x="42" y="28" width="12" height="28" rx="6" style="fill:var(--accent)"/>
            <circle cx="48" cy="116" r="14" style="stroke:var(--accent-secondary)" stroke-opacity="0.7" stroke-width="2"/>
          </g>
        </svg>
      `;

    case "games":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="52%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="930" cy="110" r="360" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.34"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
            <linearGradient id="${uid}_card" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.32"/>
              <stop offset="100%" style="stop-color:var(--accent-secondary);stop-opacity:0.06"/>
            </linearGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g style="stroke:var(--accent)" stroke-opacity="0.16" stroke-width="1.4">
            <polygon points="730,30 770,53 770,99 730,122 690,99 690,53"/>
            <polygon points="815,30 855,53 855,99 815,122 775,99 775,53"/>
            <polygon points="772,105 812,128 812,174 772,197 732,174 732,128"/>
            <polygon points="857,105 897,128 897,174 857,197 817,174 817,128"/>
          </g>
          <g transform="translate(860 35) rotate(8)">
            <rect x="0" y="18" width="120" height="165" rx="16" fill="url(#${uid}_card)" style="stroke:var(--accent)" stroke-opacity="0.55" stroke-width="2"/>
            <rect x="92" y="0" width="126" height="172" rx="16" style="fill:var(--banner-panel-fill);stroke:var(--accent-secondary)" stroke-opacity="0.65" stroke-width="2"/>
            <circle cx="155" cy="78" r="26" style="stroke:var(--accent)" stroke-opacity="0.78" stroke-width="2.5"/>
            <path d="M145 78H165M155 68V88" style="stroke:var(--accent)" stroke-width="2.5" stroke-linecap="round"/>
          </g>
          <path d="M480 230L1160 22" style="stroke:var(--accent)" stroke-opacity="0.28" stroke-width="2"/>
        </svg>
      `;

    case "crosshair":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="55%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="920" cy="130" r="320" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.34"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g style="stroke:var(--accent)" stroke-opacity="0.22" stroke-width="1.5">
            <line x1="520" y1="130" x2="1160" y2="130"/>
            <line x1="920" y1="14" x2="920" y2="246"/>
            <path d="M620 122V138M670 125V135M720 120V140M770 125V135M820 120V140M1020 120V140M1070 125V135M1120 122V138"/>
          </g>
          <g transform="translate(920 130)">
            <circle r="110" style="stroke:var(--accent-secondary)" stroke-opacity="0.38" stroke-width="2"/>
            <circle r="78" style="stroke:var(--accent)" stroke-opacity="0.55" stroke-width="2.5" stroke-dasharray="40 16"/>
            <circle r="44" style="stroke:var(--accent)" stroke-opacity="0.85" stroke-width="2"/>
            <rect x="-32" y="-2.5" width="22" height="5" rx="1" style="fill:var(--accent)"/>
            <rect x="10" y="-2.5" width="22" height="5" rx="1" style="fill:var(--accent)"/>
            <rect x="-2.5" y="-32" width="5" height="22" rx="1" style="fill:var(--accent)"/>
            <rect x="-2.5" y="10" width="5" height="22" rx="1" style="fill:var(--accent)"/>
            <circle r="3.5" style="fill:var(--banner-dot-core)"/>
          </g>
        </svg>
      `;

    case "tweaks":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="50%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="920" cy="130" r="340" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent-secondary);stop-opacity:0.36"/>
              <stop offset="55%" style="stop-color:var(--accent);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g style="stroke:var(--accent)" stroke-opacity="0.34" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M520 75H680L720 115H845"/>
            <path d="M580 185H700L745 145H845"/>
            <path d="M995 110H1075L1110 75H1185"/>
            <path d="M995 150H1090L1130 190H1185"/>
            <circle cx="520" cy="75" r="4" style="fill:var(--accent)"/>
            <circle cx="580" cy="185" r="4" style="fill:var(--accent-secondary)"/>
            <circle cx="1110" cy="75" r="4" style="fill:var(--accent)"/>
          </g>
          <g transform="translate(845 55)">
            <rect x="0" y="0" width="150" height="150" rx="22" style="fill:var(--banner-panel-fill);stroke:var(--accent-secondary)" stroke-width="3"/>
            <rect x="20" y="20" width="110" height="110" rx="14" style="fill:var(--accent-soft);stroke:var(--accent)" stroke-width="2"/>
            <path d="M84 36L52 80H74L68 114L100 68H78L84 36Z" style="fill:var(--accent);stroke:var(--banner-dot-core)" stroke-width="1.5" stroke-linejoin="round"/>
          </g>
        </svg>
      `;

    case "profiles":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="55%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="900" cy="120" r="320" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.34"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g transform="translate(720 40)">
            <rect x="130" y="28" width="230" height="145" rx="18" style="fill:var(--accent-soft);stroke:var(--accent)" stroke-opacity="0.35" stroke-width="1.8" transform="rotate(6 245 100)"/>
            <rect x="65" y="14" width="230" height="145" rx="18" style="fill:var(--accent-soft);stroke:var(--accent-secondary)" stroke-opacity="0.45" stroke-width="1.8" transform="rotate(-3 180 86)"/>
            <rect x="0" y="26" width="240" height="150" rx="18" style="fill:var(--banner-panel-fill);stroke:var(--accent)" stroke-opacity="0.7" stroke-width="2"/>
            <circle cx="38" cy="64" r="14" style="fill:var(--accent-soft);stroke:var(--accent)" stroke-width="2"/>
            <rect x="66" y="54" width="110" height="8" rx="4" style="fill:var(--banner-title)" opacity="0.78"/>
            <rect x="66" y="70" width="70" height="6" rx="3" style="fill:var(--text-secondary)" opacity="0.5"/>
            <rect x="24" y="106" width="192" height="12" rx="6" style="fill:var(--accent-soft)"/>
            <rect x="24" y="106" width="132" height="12" rx="6" style="fill:var(--accent)"/>
            <rect x="24" y="132" width="90" height="8" rx="4" style="fill:var(--accent-secondary)" opacity="0.6"/>
            <rect x="128" y="132" width="88" height="8" rx="4" style="fill:var(--accent)" opacity="0.45"/>
          </g>
        </svg>
      `;

    case "settings":
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="50%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <linearGradient id="${uid}_ring" x1="720" y1="20" x2="1140" y2="240" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent)"/>
              <stop offset="50%" style="stop-color:var(--accent-secondary)"/>
              <stop offset="100%" style="stop-color:var(--accent-strong)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="930" cy="130" r="320" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.32"/>
              <stop offset="55%" style="stop-color:var(--accent-secondary);stop-opacity:0.16"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g transform="translate(930 130)">
            <circle r="115" stroke="url(#${uid}_ring)" stroke-width="3" stroke-opacity="0.45" stroke-dasharray="24 12"/>
            <circle r="78" stroke="url(#${uid}_ring)" stroke-width="5" stroke-opacity="0.82"/>
            <circle r="40" style="fill:var(--banner-panel-fill);stroke:var(--accent)" stroke-opacity="0.45" stroke-width="2"/>
            <circle r="14" style="fill:var(--accent)" opacity="0.85"/>
            <circle cx="-130" cy="-42" r="14" style="fill:var(--accent)" opacity="0.85"/>
            <circle cx="-148" cy="12" r="12" style="fill:var(--accent-secondary)" opacity="0.8"/>
            <circle cx="-122" cy="62" r="13" style="fill:var(--accent-strong)" opacity="0.78"/>
            <circle cx="132" cy="-35" r="13" style="fill:var(--accent-secondary)" opacity="0.82"/>
            <circle cx="126" cy="45" r="15" style="fill:var(--accent)" opacity="0.75"/>
          </g>
        </svg>
      `;

    case "converter":
    default:
      return `
        <svg class="${extraClass}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 260" preserveAspectRatio="xMidYMid slice" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}_bg" x1="0" y1="0" x2="1200" y2="260" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--banner-bg-1)"/>
              <stop offset="55%" style="stop-color:var(--banner-bg-2)"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-3)"/>
            </linearGradient>
            <radialGradient id="${uid}_glow" cx="880" cy="120" r="340" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.36"/>
              <stop offset="60%" style="stop-color:var(--accent-secondary);stop-opacity:0.15"/>
              <stop offset="100%" style="stop-color:var(--banner-bg-1);stop-opacity:0"/>
            </radialGradient>
            <linearGradient id="${uid}_beam" x1="420" y1="220" x2="1120" y2="30" gradientUnits="userSpaceOnUse">
              <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0"/>
              <stop offset="50%" style="stop-color:var(--accent);stop-opacity:0.9"/>
              <stop offset="100%" style="stop-color:var(--accent-secondary);stop-opacity:0.25"/>
            </linearGradient>
          </defs>
          <rect width="1200" height="260" fill="url(#${uid}_bg)"/>
          <rect width="1200" height="260" fill="url(#${uid}_glow)"/>
          <g style="stroke:var(--accent)" stroke-opacity="0.12" stroke-width="1">
            <path d="M0 190H1200M0 218H1200M0 245H1200"/>
            <path d="M520 160L320 260M640 160L520 260M760 160L720 260M880 160L940 260M1000 160L1160 260"/>
          </g>
          <g transform="translate(915 130)">
            <circle r="118" style="stroke:var(--accent)" stroke-opacity="0.22" stroke-width="1.5" stroke-dasharray="12 10"/>
            <circle r="88" style="stroke:var(--accent-secondary)" stroke-opacity="0.45" stroke-width="2" stroke-dasharray="50 18"/>
            <circle r="56" style="stroke:var(--accent)" stroke-opacity="0.72" stroke-width="2.5"/>
            <circle r="22" style="fill:var(--accent-soft);stroke:var(--accent)" stroke-width="2"/>
            <circle r="4" style="fill:var(--banner-dot-core)"/>
            <path d="M-135 0H-68M68 0H135M0 -135V-68M0 68V135" style="stroke:var(--accent)" stroke-opacity="0.55" stroke-width="2"/>
            <path d="M-74 -74L-54 -54M74 -74L54 -54M-74 74L-54 54M74 74L54 54" style="stroke:var(--accent-secondary)" stroke-opacity="0.5" stroke-width="1.5"/>
          </g>
          <path d="M460 230C620 165 740 155 915 130" stroke="url(#${uid}_beam)" stroke-width="3"/>
          <path d="M510 245C680 195 790 140 1130 62" style="stroke:var(--accent-secondary)" stroke-opacity="0.42" stroke-width="1.5" stroke-dasharray="6 6"/>
          <g transform="translate(650 56)" opacity="0.55">
            <rect x="0" y="0" width="90" height="4" rx="2" style="fill:var(--accent)"/>
            <rect x="0" y="12" width="135" height="3" rx="1.5" style="fill:var(--accent-secondary)" opacity="0.65"/>
            <rect x="0" y="22" width="60" height="3" rx="1.5" style="fill:var(--accent)" opacity="0.45"/>
          </g>
        </svg>
      `;
  }
}
