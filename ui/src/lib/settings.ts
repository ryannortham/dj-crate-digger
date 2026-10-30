export interface SettingSpec {
  key: string;
  label: string;
  options: [number, string, string][];
  default: number;
  zeroIsOff?: boolean;
}
export const setsPerSearchSetting: SettingSpec = {
  key: "max_tracklists_per_search",
  label: "Sets per artist",
  options: [1, 2, 3, 4, 5].map((value) => [
    value,
    String(value),
    `Search the latest ${value} ${value === 1 ? "set" : "sets"} per artist.`,
  ]),
  default: 2,
};
export const settingFields: SettingSpec[] = [
  {
    key: "search_target_exploration_share",
    label: "Explore",
    options: [
      [
        0,
        "0%",
        "Choose searches from collection support and your DJ priorities.",
      ],
      [
        0.1,
        "10%",
        "Use 10% of searches to explore less familiar artists from your collection.",
      ],
      [
        0.2,
        "20%",
        "Use 20% of searches to explore less familiar artists from your collection.",
      ],
      [
        0.3,
        "30%",
        "Use 30% of searches to explore less familiar artists from your collection.",
      ],
      [
        0.4,
        "40%",
        "Use 40% of searches to explore less familiar artists from your collection.",
      ],
    ],
    default: 0.2,
  },
  {
    key: "popularity_preference",
    label: "Popularity",
    options: [
      [-1, "Strongly avoid", "Strongly avoid popular tracks."],
      [-0.5, "Avoid", "Avoid popular tracks."],
      [0, "No preference", "Popular tracks rank like any other."],
      [0.5, "Prefer", "Prefer popular tracks."],
      [1, "Strongly prefer", "Strongly prefer popular tracks."],
    ],
    default: 0,
  },
  {
    key: "freshness_half_life_days",
    label: "Track age",
    zeroIsOff: true,
    options: [
      [0, "Off", "Track age does not affect recommendations."],
      [
        180,
        "Slowly",
        "Tracks lose priority after about six months, unless DJs keep playing them.",
      ],
      [
        90,
        "Steadily",
        "Tracks lose priority after about three months, unless DJs keep playing them.",
      ],
      [
        30,
        "Quickly",
        "Tracks lose priority after about a month, unless DJs keep playing them.",
      ],
      [
        14,
        "Very quickly",
        "Tracks lose priority after about two weeks, unless DJs keep playing them.",
      ],
    ],
    default: 180,
  },
];
