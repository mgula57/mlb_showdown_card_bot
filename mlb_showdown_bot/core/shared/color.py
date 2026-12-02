import webcolors

# 04/05 TEMPLATE COLOR FOR EACH CURRENT TEAM COLOR. GUESSING FROM WEB COLOR NAMES (`color_name`)
# GETS SEVERAL OF THESE WRONG, SO THEY'RE LISTED. OTHER COLORS (HISTORICAL, NON-MLB) STILL USE THE GUESS.
TEAM_TEMPLATE_COLORS_04_05: dict[tuple[int, int, int], str] = {
    # BLACK / GRAY
    (0, 0, 0): 'BLACK',             # MIA 2ND
    (25, 25, 25): 'BLACK',          # CIN 2ND
    (39, 37, 31): 'BLACK',          # CHW, BAL 2ND, PIT 2ND, SFG 2ND
    (196, 206, 211): 'GRAY',        # NYY 2ND
    (196, 206, 212): 'GRAY',        # CHW 2ND, COL 2ND
    # BLUE
    (0, 45, 98): 'BLUE',            # HOU 2ND
    (0, 45, 114): 'BLUE',           # NYM, PHI 2ND
    (0, 50, 99): 'BLUE',            # LAA 2ND
    (0, 50, 120): 'BLUE',           # TEX 2ND
    (0, 56, 93): 'BLUE',            # CLE 2ND
    (0, 70, 135): 'BLUE',           # KCR
    (0, 90, 156): 'BLUE',           # LAD
    (14, 51, 134): 'BLUE',          # CHC
    (19, 74, 142): 'BLUE',          # TOR
    # DARK BLUE
    (0, 43, 92): 'DARK_BLUE',       # MIN 2ND
    (9, 44, 92): 'DARK_BLUE',       # TBR
    (12, 35, 64): 'DARK_BLUE',      # DET, NYY, BOS 2ND, STL 2ND
    (12, 44, 86): 'DARK_BLUE',      # SEA
    (18, 40, 75): 'DARK_BLUE',      # MIL
    (19, 39, 79): 'DARK_BLUE',      # ATL 2ND
    (20, 34, 90): 'DARK_BLUE',      # WSN 2ND
    # LIGHT BLUE / TEAL
    (0, 163, 224): 'LIGHT_BLUE',    # MIA
    (143, 188, 230): 'LIGHT_BLUE',  # TBR 2ND
    (0, 92, 92): 'TEAL',            # SEA 2ND
    (48, 206, 216): 'TEAL',         # ARI 2ND
    # RED
    (167, 25, 48): 'RED',           # ARI
    (171, 0, 3): 'RED',             # WSN
    (186, 0, 33): 'RED',            # LAA
    (189, 48, 57): 'RED',           # BOS
    (192, 17, 31): 'RED',           # TEX
    (196, 30, 58): 'RED',           # STL
    (198, 1, 31): 'RED',            # CIN
    (204, 52, 51): 'RED',           # CHC 2ND
    (206, 17, 65): 'RED',           # ATL
    (211, 17, 69): 'RED',           # MIN
    (229, 0, 34): 'RED',            # CLE
    (232, 24, 40): 'RED',           # PHI
    (232, 41, 28): 'RED',           # TOR 2ND
    (239, 62, 66): 'RED',           # LAD 2ND
    # ORANGE
    (223, 70, 1): 'ORANGE',         # BAL
    (235, 110, 31): 'ORANGE',       # HOU
    (250, 70, 22): 'ORANGE',        # DET 2ND
    (252, 89, 16): 'ORANGE',        # NYM 2ND
    (253, 90, 30): 'ORANGE',        # SFG
    # YELLOW / GOLD
    (189, 155, 96): 'GOLD',         # KCR 2ND
    (219, 168, 32): 'YELLOW',       # SDP 2ND
    (225, 164, 37): 'YELLOW',       # PIT
    (239, 178, 30): 'YELLOW',       # ATH 2ND
    (255, 197, 47): 'YELLOW',       # MIL 2ND
    # OTHER
    (0, 56, 49): 'GREEN',           # ATH
    (47, 36, 29): 'BROWN',          # SDP
    (51, 51, 102): 'PURPLE',        # COL
}

# STAND-INS USED WHILE A COLOR'S TEMPLATE ART IS MISSING
TEMPLATE_COLOR_FALLBACKS_04_05: dict[str, str] = {
    'LIGHT_BLUE': 'BLUE',
    'TEAL': 'GREEN',
}

def color_name(color_tuple: tuple[int, int, int]) -> str:
    """Name of color. Will return closest value if no match."""
    
    color_tuple = color_tuple[:3]  # Ignore alpha if present
    try:
        closest_name = actual_name = webcolors.rgb_to_name(color_tuple)
    except ValueError:
        closest_name = __closest_color(color_tuple)
        actual_name = None
    final_css_color = actual_name or closest_name            
    match final_css_color:
        case 'darkslategray':
            # DARK SLATE GRAY HAS WIDE RANGE
            # APPLY GREEN TO THOSE WITH NO RED IN PROFILE
            red = color_tuple[0]
            green = color_tuple[1]
            if (green - red) > 40:
                return 'GREEN'
            else:
                return 'GRAY'
        case 'midnightblue' | 'darkblue' | 'deepskyblue' | 'navy' | 'cornflowerblue' | 'teal' | 'skyblue': return 'BLUE'
        case 'green' | 'darkkhaki' | 'forestgreen' | 'darkcyan': return 'GREEN'
        case 'crimson' | 'firebrick' | 'darkred' | 'red' | 'maroon' | 'tomato': return 'RED'
        case 'black': return 'BLACK'
        case 'lightgray' | 'silver': return 'GRAY'
        case 'orangered' | 'chocolate' | 'darkorange' | 'coral': return 'ORANGE'
        case 'gold' | 'goldenrod' | 'lemonchiffon': return 'YELLOW'
        case 'darkslateblue': return 'PURPLE'
        case 'brown' | 'saddlebrown' | 'sandybrown' | 'wheat' | 'peru': return 'BROWN'
        case _: return None    

def __closest_color(requested_color: tuple[int,int,int]) -> str:
    """Closest matched name of color given rgbs"""
    min_colors = {}
    for name in webcolors.names("css3"):
        r_c, g_c, b_c = webcolors.name_to_rgb(name)
        rd = (r_c - requested_color[0]) ** 2
        gd = (g_c - requested_color[1]) ** 2
        bd = (b_c - requested_color[2]) ** 2
        min_colors[(rd + gd + bd)] = name
    
    return min_colors[min(min_colors.keys())]