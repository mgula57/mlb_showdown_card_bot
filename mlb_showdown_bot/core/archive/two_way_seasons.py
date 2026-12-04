class TwoWaySeasons:
    """Player seasons archived as two-way: one hitter row (`{year}-{bref_id}`) and one pitcher row
    (`{year}-{bref_id}-(pitcher)`), which card builds pair into a two-way card.

    Tagged per season, not per player, so a player's other seasons stay single-role.

    The list is:
      - Every season with 20+ IP and 20+ games in the field or at DH (MLB's 20/20 two-way rule, counting
        every game in the field or at DH as a start). From the 2026-12-01 two-way audit of the archive.
      - Every season that was already tagged before that audit (Ohtani, Sudhoff, Mercer, Dunn, Howell,
        Hickman), kept as-is even when it misses the bar.
      - Hand-picked seasons that miss the bar on a technicality, e.g. a pinch-hitting pitcher (Kieschnick 2003).

    2026+ seasons come from the MLB API, which flags two-way players itself, so they aren't listed here.
    Archive rows for new entries are filled by `TwoWaySeasonBackfill`.
    """

    SEASONS: dict[str, tuple[int, ...]] = {
        'powelab01': (1884,),  # Abner Powell
        'vossal01':  (1884,),  # Alex Voss
        'mclauba01': (1884,),  # Barney McLaughlin
        'wisebi01':  (1884,),  # Bill Wise
        'blackbo01': (1884,),  # Bob Black
        'buffich01': (1884, 1885, 1886, 1887),  # Charlie Buffinton
        'gagusch01': (1884,),  # Charlie Geggus
        'mortoch01': (1884,),  # Charlie Morton
        'sweench01': (1884, 1885, 1887),  # Charlie Sweeney
        'burnsdi01': (1884,),  # Dick Burns
        'meinkfr01': (1884,),  # Frank Meinke
        'wiedmst01': (1884,),  # George Weidman
        "o'dayha01": (1884,),  # Hank O'Day
        'boylehe01': (1884, 1885),  # Henry Boyle
        'oberbhe01': (1884,),  # Henry Oberbeck
        'gormaja01': (1884,),  # Jack Gorman
        'whitnji01': (1884, 1885, 1886),  # Jim Whitney
        'colemjo01': (1884, 1885, 1886),  # John Coleman
        'morrijo01': (1884,),  # John Morrill
        'wardjo01':  (1884,),  # John Ward
        'sylvelo01': (1884,),  # Lou Sylvester
        'dorgami01': (1884,),  # Mike Dorgan
        'recciph01': (1884, 1885),  # Phil Reccius
        'moffesa01': (1884,),  # Sam Moffet
        "o'neiti01": (1884,),  # Tip O'Neill
        'mccarto01': (1884,),  # Tommy McCarthy
        'mullato01': (1884, 1886, 1889, 1890),  # Tony Mullane
        'robinya01': (1884,),  # William Robinson
        'wymanfr01': (1884,),  # Willis Wyman
        'terryad01': (1885, 1886, 1887, 1890),  # Adonis Terry
        'richada01': (1885, 1886),  # Danny Richardson
        'pfefffr01': (1885,),  # Fred Pfeffer
        'corkhpo01': (1885,),  # John Corkhill
        'burnsoy01': (1885,),  # Thomas Burns
        'carutbo01': (1886, 1887, 1888, 1890, 1892),  # Bob Caruthers
        'ferguch01': (1886, 1887),  # Charlie Ferguson
        'foutzda01': (1886, 1887, 1888, 1889, 1890, 1891, 1892),  # Dave Foutz
        'craneed01': (1886,),  # Ed Crane
        'dailyed01': (1886, 1887, 1888, 1890, 1891),  # Ed Daily
        'heckegu01': (1886, 1887, 1888, 1889, 1890),  # Guy Hecker
        'ryanji01':  (1886, 1887, 1888),  # Jimmy Ryan
        'flynnjo02': (1886,),  # Jocko Flynn
        'conwape01': (1886,),  # Pete Conway
        'sewared01': (1887,),  # Ed Seward
        'vanhage01': (1887, 1888, 1890, 1891),  # George Van Haltren
        'cahiljo01': (1887,),  # John Cahill
        'twitcla01': (1887, 1890, 1891),  # Larry Twitchell
        'sandebe01': (1888, 1891, 1892),  # Ben Sanders
        'gilksbo01': (1888, 1890),  # Bob Gilks
        'stratsc01': (1888, 1889, 1892, 1893),  # Scott Stratton
        'maulal01':  (1889, 1891),  # Al Maul
        'ewingbu01': (1889,),  # Buck Ewing
        'hatfigi01': (1889,),  # Gil Hatfield
        'mattimi01': (1889,),  # Mike Mattimore
        'ehretre01': (1889,),  # Red Ehret
        'spragch01': (1890,),  # Charlie Sprague
        'osborfr01': (1890,),  # Fred Osborne
        'burkeje01': (1890,),  # Jesse Burkett
        'stiveja01': (1891, 1894, 1896, 1897),  # Jack Stivetts
        'shearjo01': (1891,),  # John Shearon
        'smithel01': (1892,),  # Elmer Smith
        'sharrja01': (1893,),  # Jack Sharrott
        'nicolge01': (1894,),  # George Nicol
        'parroto01': (1894, 1895, 1896),  # Tom Parrott
        'mercewi01': (1894, 1895, 1896, 1897, 1898, 1899, 1900, 1901, 1902),  # Win Mercer
        'boydja01':  (1895,),  # Jake Boyd
        'gleaski01': (1895,),  # Kid Gleason
        'mccreto01': (1895,),  # Tom McCreery
        'wallabo01': (1896,),  # Bobby Wallace
        'dunnja01':  (1897, 1898, 1899, 1900, 1901, 1902, 1903, 1904),  # Jack Dunn
        'tanneje01': (1897,),  # Jesse Tannehill
        'callani01': (1897, 1902, 1903),  # Jimmy Callahan
        'mcallsp01': (1897,),  # Sport McAllister
        'thornwa01': (1897, 1898),  # Walter Thornton
        'sudhowi01': (1897, 1898, 1899, 1900, 1901, 1902, 1903, 1904, 1905),  # Willie Sudhoff
        'donovbi01': (1898,),  # Bill Donovan
        'gettich01': (1898,),  # Charlie Gettig
        'hickmch01': (1898, 1899, 1900, 1901, 1902, 1903, 1904, 1905, 1906, 1907, 1908),  # Charlie Hickman
        'seymocy01': (1898,),  # Cy Seymour
        'isbelfr01': (1898,),  # Frank Isbell
        'woodswa01': (1898,),  # Walt Woods
        'howelha01': (1899, 1900, 1901, 1902, 1903, 1904, 1905, 1906, 1907, 1908, 1909),  # Harry Howell
        'gearda01':  (1901,),  # Dale Gear
        'menefjo01': (1901, 1902),  # John Menefee
        'harveza01': (1901,),  # Zaza Harvey
        'yeagejo01': (1902,),  # Joe Yeager
        'leewa01':   (1902, 1903),  # Wyatt Lee
        'dunleja01': (1903, 1904),  # Jack Dunleavy
        'hackeji01': (1903,),  # Jim Hackett
        'carnepa01': (1903, 1904),  # Pat Carney
        'orthal01':  (1904,),  # Al Orth
        'wickebo01': (1904,),  # Bob Wicker
        'lushjo01':  (1904, 1906),  # Johnny Lush
        'hynespa01': (1904,),  # Pat Hynes
        'hilleho01': (1905,),  # Homer Hillebrand
        'hessot01':  (1905,),  # Otto Hess
        'hoelsar01': (1906,),  # Art Hoelskoetter
        'coombja01': (1908,),  # Jack Coombs
        'whitedo01': (1909,),  # Doc White
        'huntege01': (1909,),  # George Hunter
        'wolteha01': (1909,),  # Harry Wolter
        'cranddo01': (1914,),  # Doc Crandall
        'sislege01': (1915, 1916),  # George Sisler
        'ricesa01':  (1916,),  # Sam Rice
        'ruthba01':  (1918, 1919),  # Babe Ruth
        'jamiech01': (1918,),  # Charlie Jamieson
        'cunnige01': (1918,),  # George Cunningham
        'bressru01': (1919,),  # Rube Bressler
        'taylobe99': (1920,),  # Ben Taylor
        'roganbu99': (1920, 1921, 1922, 1923, 1924, 1926, 1927, 1928),  # Bullet Rogan
        'eayrsed01': (1920,),  # Eddie Eayrs
        'laneis01':  (1920, 1921),  # Isaac Lane
        'jeffrji01': (1920, 1921),  # Jim Jeffries
        'lyonsji01': (1920,),  # Jimmie Lyons
        'donaljo03': (1920, 1921),  # John Donaldson
        'mendejo99': (1920,),  # José Méndez
        'torricr99': (1921, 1923, 1927, 1928),  # Cristóbal Torriente
        'kenyoha01': (1921, 1924, 1925, 1926),  # Harry Kenyon
        'leonabo01': (1922,),  # Bobo Leonard
        'pedroeu01': (1922,),  # Eustaquio Pedroso
        'hamptle01': (1922,),  # Lewis Hampton
        'owensos01': (1922,),  # Oscar Owens
        'silvape01': (1922,),  # Pedro Silva
        'johnswa04': (1922,),  # Wade Johnston
        'wilsoan01': (1923,),  # Andrew Wilson
        'coopeda02': (1923,),  # Darltie Cooper
        'montaes01': (1923, 1925),  # Esteban Montalvo
        'dihigma99': (1923, 1924, 1925, 1926, 1929, 1935, 1936),  # Martín Dihigo
        'charlos99': (1923,),  # Oscar Charleston
        'millepe01': (1923,),  # Percy Miller
        'glassca01': (1924,),  # Carl Glass
        'bellco99':  (1924,),  # Cool Papa Bell
        'gurleea01': (1924, 1925),  # Earl Gurley
        'daniefr01': (1924,),  # Fred Daniels
        'fabreis01': (1924, 1925, 1927, 1929),  # Isidro Fabré
        'estraos01': (1924,),  # Oscar Estrada
        'smithbo02': (1925,),  # Bob Smith
        'davissa01': (1925,),  # Saul Davis
        'martist02': (1925,),  # Stack Martin
        'barobe01':  (1926,),  # Bernardo Baró
        'rileed01':  (1926, 1927),  # Ed Rile
        'bellfr02':  (1926,),  # Fred Bell
        'bentlja01': (1926,),  # Jack Bentley
        'coonejo01': (1926,),  # Johnny Cooney
        'farrelu02': (1926, 1927),  # Luther Farrell
        'garcico01': (1927,),  # Cocaína García
        'milleed05': (1927, 1928, 1929),  # Eddie Miller
        'stevefr01': (1927,),  # Frank Stevens
        'hubbaje01': (1927,),  # Jesse Hubbard
        'alonsro01': (1927, 1928),  # Rogelio Alonso
        'orwolos01': (1928,),  # Ossie Orwoll
        'hickswe01': (1928,),  # Wesley Hicks
        'willijo04': (1929, 1930),  # John Williams
        'birdile01': (1929,),  # Leo Birdine
        'powelme01': (1929,),  # Malvin Powell
        'winteni01': (1929,),  # Nip Winters
        'cannawa01': (1929,),  # Walter Cannady
        'radclte01': (1930,),  # Ted Radcliffe
        'mitchge01': (1931,),  # George Mitchell
        'gisenwi01': (1931,),  # Willie Gisentaner
        'brittge01': (1932,),  # George Britt
        'currygo01': (1932, 1941, 1943, 1944),  # Homer Curry
        'stronjo02': (1932,),  # Joe Strong
        'matlole01': (1932,),  # Leroy Matlock
        'salazla01': (1932, 1936),  # Lázaro Salazar
        'brownra99': (1932, 1943, 1945),  # Ray Brown
        'parnero01': (1932,),  # Roy Parnell
        'mcdufte01': (1932,),  # Terris McDuffie
        'dialke01':  (1933,),  # Kermit Dial
        'parketo01': (1934, 1942, 1948),  # Tom Parker
        'reisbo01':  (1935,),  # Bobby Reis
        'mathive01': (1940,),  # Verdell Mathis
        'dayle99':   (1941, 1942, 1943),  # Leon Day
        'nayloea01': (1942,),  # Earl Naylor
        'brownba02': (1943, 1944),  # Barney Brown
        'adamsem01': (1943,),  # Emery Adams
        'farreke01': (1943,),  # Kerby Farrell
        'hoskida01': (1944, 1945, 1946),  # Dave Hoskins
        'davisjo07': (1944, 1947),  # Johnny Davis
        'foxxji01':  (1945,),  # Jimmie Foxx
        'montere01': (1945,),  # Rene Monteagudo
        'thurmbo01': (1948,),  # Bob Thurman
        'fieldwi01': (1948,),  # Wilmer Fields
        'smithwi02': (1964,),  # Willie Smith
        'kiescbr01': (2003,),  # Brooks Kieschnick (mostly a pinch hitter, so short of 20 field/DH games)
        'ohtansh01': (2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025),  # Shohei Ohtani
        'lorenmi01': (2019,),  # Michael Lorenzen
    }

    @classmethod
    def is_two_way(cls, bref_id: str | None, year: int | str | None) -> bool:
        """True when the player's season is archived as two-way."""
        if not bref_id or year is None:
            return False
        return int(year) in cls.SEASONS.get(bref_id, ())

    @classmethod
    def all(cls) -> list[tuple[str, int]]:
        """Every (bref_id, year) two-way season."""
        return [(bref_id, year) for bref_id, years in cls.SEASONS.items() for year in years]
