"""
Supabase client configuration and utilities for the MLB Showdown Bot.

Handles file uploads to Supabase Storage buckets and general Supabase operations.
"""

import mimetypes
import os
from pathlib import Path
from typing import TYPE_CHECKING, Optional
import logging

if TYPE_CHECKING:
    from supabase import Client

logger = logging.getLogger(__name__)


class SupabaseClientManager:
    """
    Manages Supabase client connections and file operations.
    
    Supports uploading files to Supabase Storage buckets with environment-based
    configuration (staging vs production).
    """
    
    _instances: dict[str, 'SupabaseClientManager'] = {}
    
    def __init__(self):
        """
        Initialize Supabase client manager.
        
        Raises:
            ValueError: If required environment variables are not set.
        """
        self.client = self._create_client()
    
    @staticmethod
    def _create_client() -> 'Client':
        """
        Create and return a Supabase client for the specified environment.
        
        Returns:
            Initialized Supabase client
            
        Raises:
            ValueError: If required environment variables are missing
        """
        url = os.getenv('SUPABASE_URL')
        key = os.getenv('SUPABASE_KEY')
        
        if not url or not key:
            raise ValueError(
                f"Missing Supabase credentials "
                f"Please set SUPABASE_URL and SUPABASE_KEY environment variables."
            )
        
        # ~40 MB OF IMPORTS (storage3 PULLS IN pyiceberg), SO ONLY PAID BY A PROCESS THAT UPLOADS -
        # gunicorn.conf.py PRELOADS IT FOR THE WEB DYNO, WHERE EVERY WORKER DOES.
        from supabase import create_client

        return create_client(url, key)
    
    def upload_file(
        self,
        bucket_name: str,
        file_path: str | Path | bytes,
        destination_path: str,
        overwrite: bool = False,
        content_type: str | None = None,
        cache_control: str = '3600'
    ) -> dict:
        """
        Upload a file to a Supabase Storage bucket.

        Args:
            bucket_name: Name of the Supabase bucket (e.g., 'card-images')
            file_path: Local file path to upload, or the file's contents
            destination_path: Path in the bucket (e.g., 'cards/2025/image.png')
            overwrite: Whether to overwrite if file exists
            content_type: MIME type to store the object as. Defaults to a guess
                from the destination extension; storage3 would otherwise send
                text/plain, which buckets with allowed_mime_types reject.
            cache_control: Seconds browsers/CDN may cache the object. Raise it for
                paths whose content never changes (e.g. content-hashed names).
        
        Returns:
            Dictionary with upload result containing:
                - 'path': The full path in the bucket
                - 'id': The file ID
                - 'success': Boolean indicating success
                - 'error': Error message if failed
        
        Example:
            >>> manager = SupabaseClientManager.get_instance()
            >>> result = manager.upload_file(
            ...     bucket_name='card-images',
            ...     file_path='/local/path/card.png',
            ...     destination_path='cards/2025/player_name.png'
            ... )
            >>> if result['success']:
            ...     print(f"Uploaded to {result['path']}")
        """
        try:
            if isinstance(file_path, bytes):
                file_content = file_path
            else:
                file_path = Path(file_path)
                if not file_path.exists():
                    return {
                        'success': False,
                        'error': f'File not found: {file_path}',
                        'path': None,
                        'id': None
                    }
                file_content = file_path.read_bytes()
            
            # Determine file options based on overwrite setting. `upsert` must be a
            # string ("true"/"false") — it's forwarded verbatim as the x-upsert header.
            # storage3 only reads `cache-control`; `cacheControl` is the JS client's name for it.
            file_options = {
                'cache-control': cache_control,
                'upsert': str(bool(overwrite)).lower()
            }

            resolved_content_type = content_type or mimetypes.guess_type(str(destination_path))[0]
            if resolved_content_type:
                file_options['content-type'] = resolved_content_type
            
            response = self.client.storage.from_(bucket_name).upload(
                destination_path,
                file_content,
                file_options
            )
            
            logger.info(f"Successfully uploaded {bucket_name}/{destination_path}")
            
            return {
                'success': True,
                'path': destination_path,
                'error': None
            }
        
        except Exception as e:
            logger.error(f"Error uploading file to Supabase: {str(e)}")
            return {
                'success': False,
                'error': str(e),
                'path': None,
            }
    
    def get_public_url(
        self,
        bucket_name: str,
        file_path: str
    ) -> str:
        """
        Get the public URL for a file in a Supabase bucket.
        
        Args:
            bucket_name: Name of the bucket
            file_path: Path to the file in the bucket
        
        Returns:
            Public URL of the file
            
        Example:
            >>> manager = SupabaseClientManager.get_instance()
            >>> url = manager.get_public_url('card-images', 'cards/2025/player.png')
            >>> print(url)
        """
        try:
            url = self.client.storage.from_(bucket_name).get_public_url(file_path)
            return url
        except Exception as e:
            logger.error(f"Error getting public URL: {str(e)}")
            return None
    
    def delete_file(
        self,
        bucket_name: str,
        file_path: str
    ) -> dict:
        """
        Delete a file from a Supabase bucket.
        
        Args:
            bucket_name: Name of the bucket
            file_path: Path to the file to delete
        
        Returns:
            Dictionary with deletion result
        """
        try:
            self.client.storage.from_(bucket_name).remove([file_path])
            logger.info(f"Successfully deleted {file_path} from {bucket_name}")
            return {
                'success': True,
                'path': file_path,
                'error': None
            }
        except Exception as e:
            logger.error(f"Error deleting file: {str(e)}")
            return {
                'success': False,
                'path': file_path,
                'error': str(e)
            }
    
    # Paths per storage `remove` call, keeping each request body small
    DELETE_BATCH_SIZE = 100

    def delete_files(
        self,
        bucket_name: str,
        file_paths: list[str]
    ) -> list[str]:
        """
        Delete many files from a Supabase bucket, in batches.

        Args:
            bucket_name: Name of the bucket
            file_paths: Paths to delete. Missing files are ignored by Supabase.

        Returns:
            Paths whose batch failed to delete (empty when everything succeeded)
        """
        paths = list(dict.fromkeys(path for path in file_paths if path))
        failed: list[str] = []
        for start in range(0, len(paths), self.DELETE_BATCH_SIZE):
            batch = paths[start:start + self.DELETE_BATCH_SIZE]
            try:
                self.client.storage.from_(bucket_name).remove(batch)
            except Exception as e:
                logger.error(f"Error deleting {len(batch)} files from {bucket_name}: {str(e)}")
                failed += batch
        return failed

    # Max entries storage `list` returns per page
    LIST_PAGE_SIZE = 1000

    def download_file(
        self,
        bucket_name: str,
        file_path: str
    ) -> bytes:
        """Contents of a file in a bucket. Raises if it can't be read."""
        return self.client.storage.from_(bucket_name).download(file_path)

    def list_file_paths(
        self,
        bucket_name: str,
        folder: str = ''
    ) -> list[str]:
        """
        Every file path under a folder, recursing into subfolders.

        Args:
            bucket_name: Name of the bucket
            folder: Folder path in the bucket (no trailing slash). Empty for the whole bucket

        Returns:
            Full paths of all files under the folder
        """
        paths: list[str] = []
        offset = 0
        while True:
            entries = self.client.storage.from_(bucket_name).list(
                folder, {'limit': self.LIST_PAGE_SIZE, 'offset': offset}
            ) or []
            for entry in entries:
                entry_path = f"{folder}/{entry['name']}" if folder else entry['name']
                # Folders are listed without an id
                if entry.get('id') is None:
                    paths += self.list_file_paths(bucket_name, entry_path)
                else:
                    paths.append(entry_path)
            if len(entries) < self.LIST_PAGE_SIZE:
                return paths
            offset += self.LIST_PAGE_SIZE

    def copy_file(
        self,
        bucket_name: str,
        from_path: str,
        to_path: str
    ) -> dict:
        """
        Copy an object within a bucket (server-side, no download round-trip).

        Args:
            bucket_name: Name of the bucket
            from_path: Existing object path
            to_path: Destination object path

        Returns:
            Dictionary with copy result ('success', 'path', 'error')
        """
        try:
            self.client.storage.from_(bucket_name).copy(from_path, to_path)
            logger.info(f"Successfully copied {bucket_name}/{from_path} to {to_path}")
            return {'success': True, 'path': to_path, 'error': None}
        except Exception as e:
            logger.error(f"Error copying file: {str(e)}")
            return {'success': False, 'path': None, 'error': str(e)}

    def list_files(
        self,
        bucket_name: str,
        path: str = ''
    ) -> list[dict]:
        """
        List files in a bucket at a given path.
        
        Args:
            bucket_name: Name of the bucket
            path: Path in the bucket to list
        
        Returns:
            List of file metadata dictionaries
        """
        try:
            files = self.client.storage.from_(bucket_name).list(path)
            return files
        except Exception as e:
            logger.error(f"Error listing files: {str(e)}")
            return []


def upload_to_supabase(
    bucket_name: str,
    file_path: str | Path,
    destination_path: str,
    overwrite: bool = False,
    content_type: str | None = None
) -> Optional[str]:
    """
    Upload a file to Supabase in a single call.

    Args:
        bucket_name: Name of the bucket
        file_path: Local file path
        destination_path: Destination path in bucket
        overwrite: Whether to replace an existing object at destination_path
        content_type: MIME type to store the object as (defaults to a guess from
            the destination extension)

    Returns:
        Public URL of the uploaded file if successful, else None

    Example:
        >>> result = upload_to_supabase(
        ...     bucket_name='card-images',
        ...     file_path='/path/to/card.png',
        ...     destination_path='cards/2025/image.png'
        ... )
    """
    manager = SupabaseClientManager()
    upload_data = manager.upload_file(
        bucket_name, file_path, destination_path,
        overwrite=overwrite, content_type=content_type,
    )
    return upload_data
