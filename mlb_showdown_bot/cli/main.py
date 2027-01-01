import typer
from dotenv import load_dotenv

load_dotenv()

# Import command modules
from .commands import card, auto_image, database, set, wotc, mlb_api, test, stats, teams, sim, challenges, storage

app = typer.Typer(
    help="MLB Showdown Bot - Create custom MLB Showdown cards",
    pretty_exceptions_enable=False
)

# Add commands
app.add_typer(database.app, name="database", help="Manages database updates and archiving")
app.add_typer(auto_image.app, name="auto_image", help="Auto image generation and suggestions")
app.add_typer(card.app, name="card", help="Generate individual player cards")
app.add_typer(set.app, name="set", help="Build custom Showdown Bot sets")
app.add_typer(wotc.app, name="wotc", help="Convert WOTC player cards to Showdown Bot format")
app.add_typer(mlb_api.app, name="mlb_api", help="Interact with the MLB Stats API")
app.add_typer(test.app, name="test", help="Run card generation tests for various players and sets")
app.add_typer(stats.app, name="stats", help="View derived league and replacement-level stats")
app.add_typer(teams.app, name="teams", help="Manage official and ASG team rosters")
app.add_typer(sim.app, name="sim", help="Run MLB Showdown season simulations")
app.add_typer(challenges.app, name="challenges", help="Rotate and manage Team Challenges")
app.add_typer(storage.app, name="storage", help="Maintain uploaded images in Supabase Storage")

if __name__ == "__main__":
    app()