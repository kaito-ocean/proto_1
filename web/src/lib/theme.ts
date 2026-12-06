import { createTheme } from "@openuidev/react-ui";

// proto_1's own colours (macos/.../Shared/Theme.swift, default theme), so the web chat matches the rest of the app:
// blue-grey dark surfaces, the Mac's system blue accent, and the 10-colour data palette for charts.

/** The data palette, in the app's order: blue, teal, green, amber, orange, red, purple, pink, indigo, lime. */
const palette = ["#3478F6", "#00A6A6", "#34A853", "#F5B800", "#FF7A24", "#F04452", "#A855F7", "#EC4899", "#6366F1", "#84CC16"];
// OpenUI hands out chart colours from the middle of the list outwards (one series gets item 5). Rotate the list so
// that middle item is blue: a single series is blue like the Mac charts, and more series spread over the palette.
const chartPalette = [...palette.slice(5), ...palette.slice(0, 5)];
const charts = {
  defaultChartPalette: chartPalette,
  barChartPalette: chartPalette,
  lineChartPalette: chartPalette,
  areaChartPalette: chartPalette,
  pieChartPalette: chartPalette,
  radarChartPalette: chartPalette,
  radialChartPalette: chartPalette,
  horizontalBarChartPalette: chartPalette,
};

const font = '-apple-system, BlinkMacSystemFont, system-ui, sans-serif';
const fonts = { fontBody: font, fontHeading: font, fontLabel: font, fontNumbers: font };

export const darkTheme = createTheme({
  ...fonts,
  ...charts,
  // Surfaces: window background, cards, raised and sunken areas
  background: "#1E222A",
  foreground: "#232831",
  popoverBackground: "#2E343E",
  sunkLight: "#1A1D24",
  sunk: "#1A1D24",
  sunkDeep: "#15181E",
  elevatedLight: "#2A2F39",
  elevated: "#2A2F39",
  elevatedStrong: "#2E343E",
  elevatedIntense: "#343B46",
  highlightSubtle: "rgba(255,255,255,0.04)",
  highlight: "rgba(255,255,255,0.06)",
  highlightStrong: "rgba(255,255,255,0.10)",
  highlightIntense: "rgba(255,255,255,0.14)",
  // Text
  textNeutralPrimary: "#FFFFFF",
  textNeutralSecondary: "rgba(255,255,255,0.72)",
  textNeutralTertiary: "rgba(255,255,255,0.54)",
  textNeutralLink: "#6FA8FF",
  textAccentPrimary: "#FFFFFF",
  // Accent (macOS system blue) and destructive
  interactiveAccentDefault: "#0A84FF",
  interactiveAccentHover: "#3395FF",
  interactiveAccentPressed: "#0070E0",
  interactiveAccentDisabled: "rgba(10,132,255,0.4)",
  interactiveDestructiveAccentDefault: "#FF6B76",
  interactiveDestructiveAccentHover: "#FF8590",
  interactiveDestructiveAccentPressed: "#E85A65",
  // Meaning colours
  textSuccessPrimary: "#34A853",
  textAlertPrimary: "#FF7A24",
  textDangerPrimary: "#FF6B76",
  textInfoPrimary: "#6FA8FF",
  textPurplePrimary: "#C084FC",
  // Lines
  borderDefault: "rgba(255,255,255,0.09)",
  borderInteractive: "rgba(255,255,255,0.13)",
  borderInteractiveEmphasis: "rgba(255,255,255,0.22)",
  borderInteractiveSelected: "#0A84FF",
  borderAccent: "#0A84FF",
  // Your messages: an accent-tinted bubble instead of a bright white one
  chatUserResponseBg: "#1F3A5F",
  chatUserResponseText: "#FFFFFF",
});

export const lightTheme = createTheme({
  ...fonts,
  ...charts,
  background: "#ECECEC",
  foreground: "#FFFFFF",
  popoverBackground: "#FFFFFF",
  sunkLight: "#F4F4F4",
  sunk: "#F0F0F0",
  sunkDeep: "#E6E6E6",
  elevatedLight: "#F6F6F6",
  elevated: "#F4F4F4",
  elevatedStrong: "#EDEDED",
  elevatedIntense: "#E4E4E4",
  textNeutralPrimary: "rgba(0,0,0,0.88)",
  textNeutralSecondary: "rgba(0,0,0,0.66)",
  textNeutralTertiary: "rgba(0,0,0,0.56)",
  textNeutralLink: "#1F5FCC",
  textAccentPrimary: "#FFFFFF",
  interactiveAccentDefault: "#007AFF",
  interactiveAccentHover: "#1A88FF",
  interactiveAccentPressed: "#0062CC",
  interactiveAccentDisabled: "rgba(0,122,255,0.4)",
  interactiveDestructiveAccentDefault: "#C8102E",
  textSuccessPrimary: "#1E7E34",
  textAlertPrimary: "#9A3F00",
  textDangerPrimary: "#C8102E",
  textInfoPrimary: "#1F5FCC",
  textPurplePrimary: "#7E22CE",
  borderDefault: "rgba(0,0,0,0.10)",
  borderInteractive: "rgba(0,0,0,0.13)",
  borderInteractiveSelected: "#007AFF",
  borderAccent: "#007AFF",
  chatUserResponseBg: "#E3EEFF",
  chatUserResponseText: "rgba(0,0,0,0.88)",
});
