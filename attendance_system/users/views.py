from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from .serializers import RegisterSerializer, LoginSerializer
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
import os
from pathlib import Path


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]

class LoginView(APIView):
    permission_classes = [permissions.AllowAny]

    @swagger_auto_schema(request_body=LoginSerializer)
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data
        refresh = RefreshToken.for_user(user)
        return Response({
            'refresh': str(refresh),
            'access': str(refresh.access_token),
            'username': user.username,
            'role': user.role
        })


class UploadPhotosView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    @swagger_auto_schema(
        operation_description="Upload one or more photos for the logged-in user. Photos will be saved to images/{username}/ with names 1.jpg, 2.jpg, etc.",
        manual_parameters=[
            openapi.Parameter(
                'photos',
                openapi.IN_FORM,
                description='One or more image files to upload',
                type=openapi.TYPE_FILE,
                required=True
            )
        ],
        responses={
            200: openapi.Response(
                description='Photos uploaded successfully',
                schema=openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    properties={
                        'message': openapi.Schema(type=openapi.TYPE_STRING),
                        'uploaded_paths': openapi.Schema(
                            type=openapi.TYPE_ARRAY,
                            items=openapi.Schema(type=openapi.TYPE_STRING)
                        ),
                        'total_photos': openapi.Schema(type=openapi.TYPE_INTEGER)
                    }
                )
            ),
            400: openapi.Response(description='Bad request')
        }
    )
    def post(self, request):
        if 'photos' not in request.FILES:
            return Response(
                {'error': 'No photos provided'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        photos = request.FILES.getlist('photos')
        if not photos:
            return Response(
                {'error': 'No photos provided'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        user = request.user
        username = user.username
        
        # Create user's image directory if it doesn't exist
        user_image_dir = Path(settings.MEDIA_ROOT) / 'images' / username
        user_image_dir.mkdir(parents=True, exist_ok=True)
        
        uploaded_paths = []
        current_images = user.images if user.images else []
        
        # Find the next number to start from
        existing_numbers = []
        for img_path in current_images:
            try:
                filename = os.path.basename(img_path)
                number = int(filename.split('.')[0])
                existing_numbers.append(number)
            except (ValueError, IndexError):
                continue
        
        next_number = max(existing_numbers) + 1 if existing_numbers else 1
        
        # Save each photo
        for photo in photos:
            # Validate file type
            if not photo.content_type.startswith('image/'):
                continue
            
            # Determine file extension
            ext = photo.name.split('.')[-1] if '.' in photo.name else 'jpg'
            filename = f"{next_number}.{ext}"
            file_path = user_image_dir / filename
            
            # Save the file
            with open(file_path, 'wb+') as destination:
                for chunk in photo.chunks():
                    destination.write(chunk)
            
            # Create relative path for storage
            relative_path = f"images/{username}/{filename}"
            uploaded_paths.append(relative_path)
            current_images.append(relative_path)
            next_number += 1
        
        # Update user's images field
        user.images = current_images
        user.save()
        
        return Response({
            'message': f'Successfully uploaded {len(uploaded_paths)} photo(s)',
            'uploaded_paths': uploaded_paths,
            'total_photos': len(current_images)
        }, status=status.HTTP_200_OK)


class ListPhotosView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get list of photo paths for the logged-in user",
        responses={200: 'List of photo paths'}
    )
    def get(self, request):
        user = request.user
        images = user.images if user.images else []
        
        # Convert relative paths to full URLs
        image_urls = []
        base_url = request.build_absolute_uri('/').rstrip('/')
        for img_path in images:
            # Construct full URL
            image_url = f"{base_url}{settings.MEDIA_URL}{img_path}"
            image_urls.append({
                'path': img_path,
                'url': image_url
            })
        
        return Response({
            'username': user.username,
            'total_photos': len(images),
            'photos': image_urls
        }, status=status.HTTP_200_OK)

