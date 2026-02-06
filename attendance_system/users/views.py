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
import cv2
import numpy as np
from pathlib import Path
from attendance_model.extract_faces import (
    extract_faces_from_images, 
    MultipleFacesError, 
    NoFaceDetectedError
)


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
        
        # Check if this is the first photo upload
        current_images = user.images if user.images else []
        is_first_photo = len(current_images) == 0
        
        # Create user's image directories if they don't exist
        user_image_dir = Path(settings.MEDIA_ROOT) / 'images' / username
        user_image_dir.mkdir(parents=True, exist_ok=True)
        
        avatar_dir = user_image_dir / 'avatar'
        avatar_dir.mkdir(parents=True, exist_ok=True)
        
        dataset_dir = user_image_dir / 'dataset'
        dataset_dir.mkdir(parents=True, exist_ok=True)
        
        dataset_paths = []
        warnings = []
        
        # Find the next number to start from for dataset images
        existing_dataset_numbers = []
        if os.path.exists(dataset_dir):
            for img_file in dataset_dir.glob('*.jpg'):
                try:
                    number = int(img_file.stem)
                    existing_dataset_numbers.append(number)
                except (ValueError, IndexError):
                    continue
        
        next_dataset_number = max(existing_dataset_numbers) + 1 if existing_dataset_numbers else 1
        
        # Check if face extraction is required
        extract_faces = getattr(settings, 'EXTRACT_FACES_ON_UPLOAD', True)
        
        # Process each photo
        for photo in photos:
            # Validate file type
            if not photo.content_type.startswith('image/'):
                continue
            
            # Reset file pointer to beginning
            photo.seek(0)
            
            # Determine file extension
            ext = photo.name.split('.')[-1] if '.' in photo.name else 'jpg'
            
            # If this is the first photo, save the raw image to avatar folder
            if is_first_photo:
                # Save raw image to avatar folder only
                avatar_filename = f"avatar.{ext}"
                avatar_file_path = avatar_dir / avatar_filename
                
                photo.seek(0)
                with open(avatar_file_path, 'wb+') as destination:
                    for chunk in photo.chunks():
                        destination.write(chunk)
                
                # Update user's avatar field
                avatar_relative_path = f"images/{username}/avatar/{avatar_filename}"
                user.avatar = avatar_relative_path
                
                is_first_photo = False  # Only the first photo in the batch gets this treatment
            
            # Process photo based on EXTRACT_FACES_ON_UPLOAD setting
            if extract_faces:
                # Extract faces from the photo
                extracted_faces = []
                try:
                    photo.seek(0)  # Reset file pointer before extraction
                    extracted_faces = extract_faces_from_images([photo], strict_single_face=True)
                except MultipleFacesError as e:
                    return Response(
                        {'error': f'Photo "{photo.name}": {str(e)}'}, 
                        status=status.HTTP_400_BAD_REQUEST
                    )
                except NoFaceDetectedError as e:
                    # If it's the first photo, we already saved it, so just warn
                    if len(current_images) == 0:
                        warnings.append(f'Photo "{photo.name}": {str(e)}. Image saved but no face data extracted.')
                    else:
                        return Response(
                            {'error': f'Photo "{photo.name}": {str(e)}'}, 
                            status=status.HTTP_400_BAD_REQUEST
                        )
                except Exception as e:
                    # If it's the first photo, we already saved it, so just warn
                    if len(current_images) == 0:
                        warnings.append(f'Error processing photo "{photo.name}": {str(e)}')
                    else:
                        return Response(
                            {'error': f'Error processing photo "{photo.name}": {str(e)}'}, 
                            status=status.HTTP_400_BAD_REQUEST
                        )
                
                # Save all extracted faces to dataset folder
                if not extracted_faces:
                    continue  # Skip photos with no faces detected (except first photo which is already saved)
                
                for face_img in extracted_faces:
                    face_filename = f"{next_dataset_number}.jpg"
                    face_file_path = dataset_dir / face_filename
                    
                    # Save the face image
                    cv2.imwrite(str(face_file_path), face_img)
                    
                    # Add to dataset paths
                    face_relative_path = f"images/{username}/dataset/{face_filename}"
                    dataset_paths.append(face_relative_path)
                    current_images.append(face_relative_path)
                    next_dataset_number += 1
            else:
                # Save photo directly without face extraction
                photo_filename = f"{next_dataset_number}.{ext}"
                photo_file_path = dataset_dir / photo_filename
                
                photo.seek(0)
                with open(photo_file_path, 'wb+') as destination:
                    for chunk in photo.chunks():
                        destination.write(chunk)
                
                # Add to dataset paths
                photo_relative_path = f"images/{username}/dataset/{photo_filename}"
                dataset_paths.append(photo_relative_path)
                current_images.append(photo_relative_path)
                next_dataset_number += 1
        
        # Update user's images field
        user.images = current_images
        user.save()
        
        # Determine message based on extraction setting
        if extract_faces:
            message = f'Successfully uploaded {len(photos)} photo(s) and extracted {len(dataset_paths)} face(s)'
        else:
            message = f'Successfully uploaded {len(photos)} photo(s)'
        
        response_data = {
            'message': message,
            'dataset_paths': dataset_paths,
            'total_photos': len(current_images)
        }
        
        if warnings:
            response_data['warnings'] = warnings
        
        return Response(response_data, status=status.HTTP_200_OK)


class ListPhotosView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_description="Get list of photo paths for the logged-in user",
        responses={200: 'List of photo paths'}
    )
    def get(self, request):
        user = request.user
        images = user.images if user.images else []
        
        # Filter to only show photos from dataset folder
        username = user.username
        dataset_images = [
            img_path for img_path in images 
            if f"images/{username}/dataset/" in img_path
        ]
        
        # Convert relative paths to full URLs
        image_urls = []
        base_url = request.build_absolute_uri('/').rstrip('/')
        for img_path in dataset_images:
            # Construct full URL
            image_url = f"{base_url}{settings.MEDIA_URL}{img_path}"
            image_urls.append({
                'path': img_path,
                'url': image_url
            })
        
        return Response({
            'username': user.username,
            'total_photos': len(dataset_images),
            'photos': image_urls
        }, status=status.HTTP_200_OK)

