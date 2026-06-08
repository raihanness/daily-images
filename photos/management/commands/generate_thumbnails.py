from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image, ImageOps

from photos.models import Photo


class Command(BaseCommand):
    help = "Generate thumbnails for photos that do not have one."

    def handle(self, *args, **options):
        photos = Photo.objects.all()

        total = photos.count()
        created = 0
        failed = 0

        self.stdout.write(f"Found {total} photo(s) without thumbnails.")

        for photo in photos:
            try:
                if not photo.image:
                    continue

                photo.image.open("rb")

                image = Image.open(photo.image)
                image = ImageOps.exif_transpose(image)

                if image.mode not in ("RGB", "L"):
                    image = image.convert("RGB")

                image.thumbnail((500, 500))

                output = BytesIO()
                image.save(output, format="JPEG", quality=80, optimize=True)
                output.seek(0)

                base_name = photo.image.name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                thumbnail_name = f"thumb_{base_name}.jpg"
                
                if photo.thumbnail:
                    photo.thumbnail.delete(save=False)

                photo.thumbnail.save(
                    thumbnail_name,
                    ContentFile(output.read()),
                    save=True,
                )

                created += 1

                self.stdout.write(
                    self.style.SUCCESS(f"Created thumbnail for photo #{photo.id}")
                )

            except Exception as error:
                failed += 1
                self.stdout.write(
                    self.style.ERROR(f"Failed photo #{photo.id}: {error}")
                )

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"Done. Created: {created}"))
        self.stdout.write(self.style.WARNING(f"Failed: {failed}"))