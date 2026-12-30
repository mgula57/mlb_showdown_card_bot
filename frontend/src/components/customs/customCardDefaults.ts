import type { CustomCardFormState } from './CustomCardBuilder';

/** Default values for the custom card form */
export const FORM_DEFAULTS: CustomCardFormState = {
    name: "", 
    player_id: null,
    player_type_override: undefined,
    team_override: null,
    year: "", 
    stats_period_type: "REGULAR", 
    start_date: null, 
    end_date: null, 
    split: null,
    league: 'MLB',
    team_selection: 'GAMES_PLAYED',
    two_way: false,

    expansion: "BS", 
    set_number: null, 
    edition: "NONE",
    add_one_to_set_year: false,
    set_year: null,
    show_year_text: false,
    disable_display_text_on_card: false,

    image_source: "AUTO", 
    image_parallel: "NONE", 
    image_parallel_coloring: "DEFAULT",
    image_coloring: "PRIMARY", 
    image_glow_multiplier: "1",
    image_url: null, 
    image_upload: null,

    is_bordered: false, 
    is_dark_mode: false, 
    hide_team_logo: false,
    is_team_colored_chart: false,
    stat_highlights_type: "NONE", 
    nickname_index: "NONE", 
    
    chart_version: "1",
    era: "DYNAMIC",
    is_variable_speed_00_01: false,
    stat_normalizer: "NONE"
};
