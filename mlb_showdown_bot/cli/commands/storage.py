import os
from pathlib import Path
from urllib.parse import urlparse

import typer

from ...core.supabase import SupabaseClientManager
from ...core.supabase.profile_image import ProfileImage, ProfileImageError

app = typer.Typer()

_PROFILE_IMAGE_BUCKETS = ('avatars', 'team_logos')


@app.callback()
def storage() -> None:
    """Maintain the files in Supabase Storage."""


@app.command("shrink-images")
def shrink_images(
    apply: bool = typer.Option(False, "--apply", help="Overwrite the stored images. Without it, only reports what would change"),
    backup_dir: Path = typer.Option(Path("mlb_showdown_bot/output/image_backups"), "--backup-dir", help="Where originals are saved before they're overwritten"),
):
    """Shrink avatars, team logos and league logos uploaded before uploads were shrunk.

    Works on the Supabase project in SUPABASE_URL / SUPABASE_KEY, so point those at prod to run it there.
    Paths and URLs stay the same. Images already small enough are left alone, so it's safe to run again.
    """
    project = urlparse(os.getenv('SUPABASE_URL') or '').netloc
    typer.echo(f"Supabase project: {project}")
    if apply:
        typer.confirm(f"Overwrite oversized images in {project}?", abort=True)

    manager = SupabaseClientManager()
    before = after = shrunk = failed = 0
    for bucket in _PROFILE_IMAGE_BUCKETS:
        for path in manager.list_file_paths(bucket):
            try:
                original = manager.download_file(bucket, path)
                image = ProfileImage.from_bytes(original)
                if not image.was_oversized or len(image.content) >= len(original):
                    continue
                if apply:
                    backup = backup_dir / project / bucket / path
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    # NEVER REPLACE AN EARLIER BACKUP: IT MAY BE THE ONLY COPY OF THE ORIGINAL
                    version = 1
                    while backup.exists() and backup.read_bytes() != original:
                        version += 1
                        backup = backup.with_name(f"{Path(path).name}.{version}")
                    backup.write_bytes(original)
                    result = manager.upload_file(bucket, image.content, path, overwrite=True, content_type=image.content_type)
                    if not result['success']:
                        raise RuntimeError(result['error'])
            except ProfileImageError as exc:
                typer.echo(f"  skipped {bucket}/{path}: {exc}", err=True)
                continue
            except Exception as exc:
                failed += 1
                typer.echo(f"  failed {bucket}/{path}: {exc}", err=True)
                continue
            shrunk += 1
            before += len(original)
            after += len(image.content)
            width, height = image.original_size
            typer.echo(f"  {bucket}/{path}: {width}x{height}, {len(original) // 1024} KB -> {len(image.content) // 1024} KB")

    typer.echo(f"{'Shrank' if apply else 'Would shrink'} {shrunk} image(s), {before // 1024} KB -> {after // 1024} KB. {failed} failed.")
    if apply and shrunk:
        typer.echo(f"Originals are in {(backup_dir / project).resolve()}")
    if failed:
        raise typer.Exit(1)
