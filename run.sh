source .venv/Scripts/activate
cd attendance_system
python manage.py makemigrations
python manage.py migrate
# python manage.py runserver
python manage.py runserver 0.0.0.0:8000