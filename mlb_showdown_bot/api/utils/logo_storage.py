import traceback
from datetime import datetime, timezone

from werkzeug.datastructures import FileStorage

from ...core.supabase import SupabaseClientManager
from .file_upload import cleanup_uploaded_file, process_uploaded_file


class LogoError(Exception):
    """A logo that couldn't be saved, with the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class LogoStorage:
    """The uploaded logo of one team or league, stored as `<folder>/logo.<ext>`.

    Callers check that the user may change it before saving or deleting.
    """

    BUCKET = 'team_logos'

    # ONLY JPG/PNG. `jpeg` BECOMES `jpg` SO ONE FOLDER NEVER HOLDS TWO LOGOS THAT DIFFER ONLY BY SPELLING
    EXTENSIONS = {'jpg': 'jpg', 'jpeg': 'jpg', 'png': 'png'}

    def __init__(self, folder: str) -> None:
        self.folder = folder

    @classmethod
    def for_team(cls, team_id: str) -> 'LogoStorage':
        return cls(team_id)

    @classmethod
    def for_league(cls, league_id: str) -> 'LogoStorage':
        return cls(f'leagues/{league_id}')

    @classmethod
    def _extension(cls, file: FileStorage) -> str | None:
        raw = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
        # FALL BACK TO THE MIME TYPE WHEN THE FILENAME HAS NO USABLE EXTENSION
        mime = (file.mimetype or '').lower().removeprefix('image/')
        return cls.EXTENSIONS.get(raw) or cls.EXTENSIONS.get(mime)

    def _stored_names(self, manager: SupabaseClientManager) -> list[str]:
        names = [item.get('name') or '' for item in manager.list_files(self.BUCKET, self.folder) or []]
        return [name for name in names if name.startswith('logo.')]

    def _public_url(self, manager: SupabaseClientManager, path: str) -> str:
        base_url = (manager.get_public_url(self.BUCKET, path) or '').split('?')[0]
        # OVERWRITING KEEPS THE SAME URL, SO WITHOUT THIS BROWSERS AND THE CDN WOULD SERVE THE OLD IMAGE
        return f'{base_url}?v={int(datetime.now(timezone.utc).timestamp())}'

    def save(self, file: FileStorage | None) -> str:
        """Store an uploaded file as the logo, replacing any before it. Returns its public URL."""
        if not file or not file.filename:
            raise LogoError('No logo file provided')
        extension = self._extension(file)
        if extension is None:
            raise LogoError('Logo must be a JPG or PNG image')

        uploaded = None
        try:
            uploaded = process_uploaded_file(file)
            manager = SupabaseClientManager()
            path = f'{self.folder}/logo.{extension}'
            result = manager.upload_file(
                self.BUCKET, uploaded['path'], path,
                overwrite=True, content_type='image/png' if extension == 'png' else 'image/jpeg',
            )
            if not result.get('success'):
                raise LogoError(result.get('error') or 'Failed to upload logo', 500)
            self.delete(keep=path)
            return self._public_url(manager, path)
        finally:
            cleanup_uploaded_file(uploaded)

    def delete(self, keep: str | None = None) -> None:
        """Delete the stored logo, optionally keeping one path: replacing a PNG with a JPG would otherwise
        leave the old file behind. Best effort, so a failure never blocks the change that led here."""
        try:
            manager = SupabaseClientManager()
            for name in self._stored_names(manager):
                path = f'{self.folder}/{name}'
                if path != keep:
                    manager.delete_file(self.BUCKET, path)
        except Exception:
            traceback.print_exc()

    def copy_from(self, source: 'LogoStorage') -> str | None:
        """Take a copy of another logo, so it survives the original being deleted. Returns its public URL,
        or None when there's nothing to copy. Best effort."""
        if source.folder == self.folder:
            return None
        try:
            manager = SupabaseClientManager()
            name = next(iter(source._stored_names(manager)), None)
            if not name:
                return None
            path = f'{self.folder}/{name}'
            # COPYING WON'T OVERWRITE, SO CLEAR ANY EARLIER LOGO FIRST
            self.delete()
            if not manager.copy_file(self.BUCKET, f'{source.folder}/{name}', path).get('success'):
                return None
            return self._public_url(manager, path)
        except Exception:
            traceback.print_exc()
            return None
