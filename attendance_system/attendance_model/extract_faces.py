"""
Face Extraction Module

Extracts faces from images using Haar Cascade classifier.
Takes a list of images and returns a list of extracted face images.
Enforces that each image contains exactly one face.
"""

import cv2
import os
import numpy as np
from pathlib import Path
from typing import List, Union, Tuple
from PIL import Image
import io


# Get the directory where this module is located
MODULE_DIR = Path(__file__).resolve().parent
HAARCASCADE_PATH = MODULE_DIR / "haarcascade_frontalface_default.xml"

# Load face detection model
face_cascade = cv2.CascadeClassifier(str(HAARCASCADE_PATH))

if face_cascade.empty():
    raise FileNotFoundError(
        f"Haar cascade file not found at {HAARCASCADE_PATH}. "
        "Please ensure haarcascade_frontalface_default.xml is in the attendance_model directory."
    )


class MultipleFacesError(Exception):
    """Raised when multiple faces are detected in an image."""
    pass


class NoFaceDetectedError(Exception):
    """Raised when no face is detected in an image."""
    pass


def _validate_face_detection(faces: np.ndarray, img_shape: Tuple[int, int]) -> Tuple[int, int, int, int]:
    """
    Validate face detection and return the best single face.
    
    Args:
        faces: Array of detected faces from detectMultiScale (shape: (n, 4))
        img_shape: Shape of the image (height, width)
    
    Returns:
        Tuple (x, y, w, h) of the best face
    
    Raises:
        NoFaceDetectedError: If no faces are detected
        MultipleFacesError: If multiple faces are detected
    """
    num_faces = len(faces) if isinstance(faces, np.ndarray) else 0
    
    if num_faces == 0:
        raise NoFaceDetectedError("No face detected in the image. Please ensure the photo contains a clear, frontal face.")
    
    if num_faces > 1:
        raise MultipleFacesError(
            f"Multiple faces detected ({num_faces} faces found). "
            "Please upload a photo with only one person."
        )
    
    # Return the single detected face
    x, y, w, h = faces[0]
    
    # Additional validation: check if face is reasonable size relative to image
    img_height, img_width = img_shape[:2]
    face_area = w * h
    img_area = img_width * img_height
    face_ratio = face_area / img_area
    
    # Face should be at least 5% of image and at most 80% of image
    if face_ratio < 0.05:
        raise NoFaceDetectedError(
            "Face is too small in the image. Please upload a closer photo of the face."
        )
    if face_ratio > 0.80:
        raise NoFaceDetectedError(
            "Face is too large in the image. Please upload a photo with more context."
        )
    
    return x, y, w, h


def extract_faces_from_images(
    images: List[Union[str, Path, np.ndarray, io.BytesIO]],
    return_as_arrays: bool = True,
    strict_single_face: bool = True
) -> List[np.ndarray]:
    """
    Extract faces from a list of images.
    
    Args:
        images: List of images. Can be:
            - File paths (str or Path)
            - NumPy arrays (BGR format)
            - File-like objects (BytesIO, Django UploadedFile, etc.)
        return_as_arrays: If True, returns list of numpy arrays. 
                         If False, returns list of file paths (not implemented yet).
        strict_single_face: If True, raises error if multiple faces or no faces detected.
                           If False, returns empty list for invalid images.
    
    Returns:
        List of extracted face images as numpy arrays (grayscale, 200x200).
        Each image should contain exactly one face.
    
    Raises:
        MultipleFacesError: If strict_single_face=True and multiple faces detected
        NoFaceDetectedError: If strict_single_face=True and no face detected
    
    Example:
        >>> faces = extract_faces_from_images(['photo1.jpg', 'photo2.jpg'])
        >>> print(f"Found {len(faces)} faces")
    """
    all_faces = []
    
    for img_input in images:
        # Load image based on input type
        img = None
        
        if isinstance(img_input, (str, Path)):
            # File path
            img = cv2.imread(str(img_input))
            if img is None:
                if strict_single_face:
                    raise ValueError(f"Could not load image from {img_input}")
                continue
        elif isinstance(img_input, np.ndarray):
            # Already a numpy array
            img = img_input.copy()
        else:
            # File-like object (BytesIO, Django UploadedFile, etc.)
            try:
                # Read bytes
                if hasattr(img_input, 'read'):
                    img_bytes = img_input.read()
                    # Reset file pointer if possible
                    if hasattr(img_input, 'seek'):
                        img_input.seek(0)
                elif hasattr(img_input, 'chunks'):
                    # Django UploadedFile
                    img_bytes = b''.join(img_input.chunks())
                    img_input.seek(0)
                else:
                    img_bytes = bytes(img_input)
                
                # Convert bytes to numpy array
                nparr = np.frombuffer(img_bytes, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                
                if img is None:
                    if strict_single_face:
                        raise ValueError(f"Could not decode image from {type(img_input)}")
                    continue
            except Exception as e:
                if strict_single_face:
                    raise ValueError(f"Error loading image: {e}")
                continue
        
        # Convert to grayscale
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # Enhanced face detection with stricter parameters
        # Using more conservative parameters to reduce false positives
        faces = face_cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,        # Smaller steps = more thorough but slower
            minNeighbors=8,          # Higher = fewer false positives (was 6)
            minSize=(80, 80),        # Larger minimum size (was 60x60)
            flags=cv2.CASCADE_SCALE_IMAGE
        )
        
        # Additional filtering: remove faces that are too small or too large
        img_height, img_width = gray.shape
        filtered_faces = []
        
        for (x, y, w, h) in faces:
            # Check if face is within reasonable bounds
            face_center_x = x + w // 2
            face_center_y = y + h // 2
            
            # Face should be within image bounds
            if (face_center_x < 0 or face_center_x > img_width or 
                face_center_y < 0 or face_center_y > img_height):
                continue
            
            # Face should have reasonable aspect ratio (not too wide or too tall)
            aspect_ratio = w / h
            if aspect_ratio < 0.6 or aspect_ratio > 1.4:
                continue
            
            # Face should not be too close to edges (likely false positive)
            margin = min(img_width, img_height) * 0.1
            if (x < margin or y < margin or 
                x + w > img_width - margin or y + h > img_height - margin):
                # Allow if face is reasonably sized (might be a close-up)
                face_ratio = (w * h) / (img_width * img_height)
                if face_ratio < 0.3:  # If face is less than 30% of image, edge detection is suspicious
                    continue
            
            filtered_faces.append((x, y, w, h))
        
        # Convert to numpy array with proper shape
        if filtered_faces:
            faces = np.array(filtered_faces)
        else:
            faces = np.array([]).reshape(0, 4)  # Empty array with shape (0, 4)
        
        # Validate that exactly one face is detected
        try:
            x, y, w, h = _validate_face_detection(faces, img.shape)
        except (NoFaceDetectedError, MultipleFacesError) as e:
            if strict_single_face:
                raise
            else:
                continue
        
        # Extract and resize the face
        face = gray[y:y+h, x:x+w]
        face = cv2.resize(face, (200, 200))
        
        # Additional quality check: ensure face has reasonable contrast
        face_std = np.std(face)
        if face_std < 15:  # Very low contrast might indicate poor quality or false positive
            if strict_single_face:
                raise NoFaceDetectedError(
                    "Face quality is too low. Please ensure good lighting and a clear face."
                )
            else:
                continue
        
        all_faces.append(face)
    
    return all_faces


def extract_faces_from_image(
    image: Union[str, Path, np.ndarray, io.BytesIO],
    strict_single_face: bool = True
) -> List[np.ndarray]:
    """
    Extract faces from a single image.
    
    Args:
        image: Single image (file path, numpy array, or file-like object)
        strict_single_face: If True, raises error if multiple faces or no faces detected.
                           If False, returns empty list for invalid images.
    
    Returns:
        List of extracted face images as numpy arrays (grayscale, 200x200).
        Should contain exactly one face if strict_single_face=True.
    
    Raises:
        MultipleFacesError: If strict_single_face=True and multiple faces detected
        NoFaceDetectedError: If strict_single_face=True and no face detected
    """
    return extract_faces_from_images([image], strict_single_face=strict_single_face)
