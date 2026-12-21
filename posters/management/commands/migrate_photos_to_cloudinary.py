import os
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand
from posters.models import StudentPlacement


class Command(BaseCommand):
    help = 'Uploads existing local student photos to Cloudinary and stores their permanent HTTPS URLs'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Re-upload even if a Cloudinary URL is already saved on the record.',
        )

    def handle(self, *args, **options):
        if not getattr(settings, 'CLOUDINARY_ACTIVE', False):
            err = getattr(settings, 'CLOUDINARY_INIT_ERROR', None)
            msg = f'Cloudinary is not active ({err}). Skipping photo migration.' if err else 'Cloudinary is not configured. Skipping photo migration.'
            self.stdout.write(self.style.WARNING(msg))
            return

        import cloudinary.uploader

        force = options.get('force', False)
        migrated = 0
        skipped = 0
        missing = 0
        failed = 0

        for student in StudentPlacement.objects.all().order_by('id'):
            current_url = (student.photo_url or '').strip()
            if current_url.startswith('http://res.cloudinary.com/'):
                student.photo_url = current_url.replace('http://res.cloudinary.com/', 'https://res.cloudinary.com/', 1)
                student.save(update_fields=['photo_url'])
                current_url = student.photo_url

            if current_url.startswith('https://res.cloudinary.com/') and not force:
                skipped += 1
                continue

            if not student.photo or not student.photo.name:
                skipped += 1
                continue

            local_path = Path(settings.MEDIA_ROOT) / student.photo.name
            if not local_path.is_file():
                self.stdout.write(self.style.WARNING(
                    f'[MISSING] id={student.id} ({student.name}): local file not found at {local_path}'
                ))
                missing += 1
                continue

            # Deterministic public_id keeps repeated runs idempotent with zero duplicate assets
            public_id = Path(student.photo.name).stem
            try:
                result = cloudinary.uploader.upload(
                    str(local_path),
                    folder='agenticx_posters/students',
                    public_id=public_id,
                    overwrite=True,
                    unique_filename=False,
                    resource_type='image',
                )
                secure_url = result.get('secure_url')
                if not secure_url:
                    raise ValueError('Cloudinary response did not include secure_url')

                student.photo_url = secure_url
                student.save(update_fields=['photo_url'])
                migrated += 1
                self.stdout.write(self.style.SUCCESS(
                    f'[UPLOADED] id={student.id} ({student.name}) -> {secure_url}'
                ))
            except Exception as exc:
                failed += 1
                self.stdout.write(self.style.ERROR(
                    f'[ERROR] id={student.id} ({student.name}): {type(exc).__name__}: {exc}'
                ))

        summary = f'Cloudinary migration complete: {migrated} uploaded, {skipped} skipped, {missing} missing, {failed} failed.'
        self.stdout.write(self.style.SUCCESS(summary) if failed == 0 else self.style.WARNING(summary))

