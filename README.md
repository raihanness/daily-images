# Daily Images

A private daily photo board web application built with Django. It allows users to upload, view, edit, and organize daily photos with automatic EXIF metadata date extraction, instant progressive previews, predictive preloading, touch gesture navigation, and a neo-brutalist design interface.

## Features

- Photo gallery sorted by date taken with year and pagination filters.
- Full-screen lightbox viewer with smooth zoom, panning, preloading, and touch gestures.
- Automated EXIF metadata date/time extraction on upload.
- Automatic image orientation correction and HEIC to JPG conversion.
- Responsive neo-brutalist design with custom interactive components and local self-hosted fonts.
- Built-in Neo-Brutalist confirmation modal for delete and logout actions.
- Media HTTP caching with Cache-Control headers and 304 Not Modified support.

## Requirements

- Python 3.10 or higher
- Dependencies listed in requirements.txt (Django, Pillow, pillow-heif, etc.)

## Installation and Setup

1. Clone the repository:
   git clone <repository-url>
   cd daily_images

2. Create a virtual environment:
   python -m venv venv

3. Activate the virtual environment:
   - On Windows:
     .\venv\Scripts\activate
   - On Linux or macOS:
     source venv/bin/activate

4. Install requirements:
   pip install -r requirements.txt

5. Configure environment variables:
   Copy .env.example to .env and adjust variables as needed:
   cp .env.example .env

6. Run database migrations:
   python manage.py migrate

7. Create an admin user:
   python manage.py createsuperuser

8. Start the development server:
   python manage.py runserver

Access the application in your browser at http://127.0.0.1:8000/

## Managing Static Files and Favicons

To collect static files for deployment:
python manage.py collectstatic --noinput

To regenerate favicon sizes from the master logo asset:
python tools/generate_favicons.py

## Running Tests

Run the Django unit test suite:
python manage.py test
