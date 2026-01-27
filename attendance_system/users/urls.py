from django.urls import path
from .views import RegisterView, LoginView, UploadPhotosView, ListPhotosView

urlpatterns = [
    path('register/', RegisterView.as_view(), name='register'),
    path('login/', LoginView.as_view(), name='login'),
    path('upload-photos/', UploadPhotosView.as_view(), name='upload-photos'),
    path('list-photos/', ListPhotosView.as_view(), name='list-photos'),
]
