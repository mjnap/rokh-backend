"""
Face Recognition Pipeline using DeepFace

A production-quality face recognition module for attendance tracking.
Supports multiple DeepFace models with clean, modular architecture.
"""

import os
import logging
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Any, Union
from collections import defaultdict

import numpy as np
import cv2
from PIL import Image
from deepface import DeepFace

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Supported models and their default thresholds
# Thresholds are distance-based (lower = more similar)
MODEL_CONFIGS = {
    "ArcFace": {"threshold": 0.68, "model": "ArcFace"},
    "Facenet512": {"threshold": 0.30, "model": "Facenet512"},
    "VGG-Face": {"threshold": 0.68, "model": "VGG-Face"},
}

# Color constants for bounding boxes
COLOR_RECOGNIZED = (0, 255, 0)  # Green for recognized faces
COLOR_UNKNOWN = (0, 0, 255)     # Red for unknown faces
COLOR_TEXT = (255, 255, 255)    # White text


def _fix_image_orientation(image: np.ndarray) -> np.ndarray:
    """
    Fix image orientation based on EXIF data.
    
    Handles EXIF orientation tags to ensure images are displayed correctly.
    Uses PIL's ImageOps for reliable orientation correction.
    
    Args:
        image: Input image as numpy array (BGR format)
        
    Returns:
        Corrected image with proper orientation (BGR format)
    """
    try:
        # Convert numpy array to PIL Image to read EXIF
        pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        
        # Try to get EXIF data (works for both old and new PIL versions)
        try:
            # For newer PIL versions
            from PIL.ExifTags import ORIENTATION
            exif = pil_image.getexif()
            if exif is not None:
                orientation = exif.get(ORIENTATION, 1)
            else:
                orientation = 1
        except (AttributeError, KeyError):
            # Fallback for older PIL versions
            try:
                exif = pil_image._getexif()
                if exif is not None:
                    orientation = exif.get(274, 1)  # ORIENTATION tag
                else:
                    orientation = 1
            except (AttributeError, KeyError):
                orientation = 1
        
        # Apply rotation based on orientation tag
        if orientation == 3:
            pil_image = pil_image.rotate(180, expand=True)
        elif orientation == 6:
            pil_image = pil_image.rotate(270, expand=True)
        elif orientation == 8:
            pil_image = pil_image.rotate(90, expand=True)
        
        # Convert back to OpenCV format
        return cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)
    except Exception as e:
        logger.warning(f"Could not fix image orientation: {e}")
        return image


def _load_image(image_path: str) -> np.ndarray:
    """
    Load image from path and handle EXIF orientation.
    
    Args:
        image_path: Path to image file
        
    Returns:
        Loaded image as numpy array (BGR format)
    """
    image = cv2.imread(image_path)
    if image is None:
        raise ValueError(f"Could not load image from {image_path}")
    
    # Fix orientation if needed
    image = _fix_image_orientation(image)
    return image


# Global cache for embeddings (key: (dataset_dir, model_name, person_name, img_path))
_embedding_cache: Dict[Tuple[str, str, str, str], np.ndarray] = {}


def clear_embedding_cache() -> None:
    """
    Clear the global embedding cache.
    
    Useful when dataset images are updated and you want to force
    re-computation of embeddings.
    """
    global _embedding_cache
    _embedding_cache.clear()
    logger.info("Embedding cache cleared")


def _load_dataset_embeddings(
    dataset_dir: str,
    model_name: str,
    use_cache: bool = True
) -> Dict[str, List[np.ndarray]]:
    """
    Load face embeddings for all persons in the dataset.
    
    Uses RetinaFace for detection and specified model for embedding.
    Caches embeddings for faster subsequent runs.
    
    Args:
        dataset_dir: Root directory containing person folders
        model_name: DeepFace model name to use
        use_cache: Whether to use cached embeddings if available
        
    Returns:
        Dictionary mapping person names to lists of their embeddings
    """
    global _embedding_cache
    
    dataset_path = Path(dataset_dir)
    if not dataset_path.exists():
        raise ValueError(f"Dataset directory does not exist: {dataset_dir}")
    
    embeddings = defaultdict(list)
    
    # Iterate through person folders
    for person_dir in sorted(dataset_path.iterdir()):
        if not person_dir.is_dir():
            continue
        
        person_name = person_dir.name
        logger.info(f"Loading embeddings for {person_name}...")
        
        # Process all images for this person
        image_files = sorted(person_dir.glob("*.jpg")) + sorted(person_dir.glob("*.jpeg")) + \
                     sorted(person_dir.glob("*.png"))
        
        if not image_files:
            logger.warning(f"No images found for {person_name}")
            continue
        
        for img_path in image_files:
            cache_key = (dataset_dir, model_name, person_name, str(img_path))
            
            # Check cache first
            if use_cache and cache_key in _embedding_cache:
                embedding = _embedding_cache[cache_key]
                embeddings[person_name].append(embedding)
                logger.debug(f"Using cached embedding for {img_path.name}")
                continue
            
            try:
                # Generate embedding using DeepFace
                # RetinaFace is the default detector (best available)
                embedding_obj = DeepFace.represent(
                    img_path=str(img_path),
                    model_name=MODEL_CONFIGS[model_name]["model"],
                    detector_backend="retinaface",
                    enforce_detection=False  # Continue even if face not detected
                )
                
                if embedding_obj:
                    # DeepFace.represent returns a list of dicts (or single dict)
                    # Each dict has 'embedding' key
                    if isinstance(embedding_obj, dict):
                        embedding = np.array(embedding_obj['embedding'])
                    else:
                        embedding = np.array(embedding_obj[0]['embedding'])
                    
                    # Cache the embedding
                    if use_cache:
                        _embedding_cache[cache_key] = embedding
                    
                    embeddings[person_name].append(embedding)
                    logger.debug(f"Loaded embedding from {img_path.name}")
                    
            except Exception as e:
                logger.warning(f"Failed to process {img_path}: {e}")
                continue
        
        if embeddings[person_name]:
            logger.info(f"Loaded {len(embeddings[person_name])} embeddings for {person_name}")
        else:
            logger.warning(f"No valid embeddings found for {person_name}")
    
    return dict(embeddings)


def _compute_distance(embedding1: np.ndarray, embedding2: np.ndarray) -> float:
    """
    Compute cosine distance between two embeddings.
    
    Args:
        embedding1: First embedding vector
        embedding2: Second embedding vector
        
    Returns:
        Cosine distance (0 = identical, higher = more different)
    """
    # Normalize embeddings
    norm1 = np.linalg.norm(embedding1)
    norm2 = np.linalg.norm(embedding2)
    
    if norm1 == 0 or norm2 == 0:
        return 1.0
    
    # Cosine similarity
    similarity = np.dot(embedding1, embedding2) / (norm1 * norm2)
    # Convert to distance (1 - similarity)
    distance = 1 - similarity
    
    return distance


def _recognize_face(
    face_embedding: np.ndarray,
    dataset_embeddings: Dict[str, List[np.ndarray]],
    threshold: float
) -> Optional[str]:
    """
    Recognize a face by comparing embedding against dataset.
    
    Args:
        face_embedding: Embedding of the face to recognize
        dataset_embeddings: Dictionary of person names to their embeddings
        threshold: Maximum distance for recognition
        
    Returns:
        Person name if recognized, None otherwise
    """
    best_match = None
    best_distance = float('inf')
    
    # Compare against all persons in dataset
    for person_name, person_embeddings in dataset_embeddings.items():
        # Compare against all embeddings for this person
        for ref_embedding in person_embeddings:
            distance = _compute_distance(face_embedding, ref_embedding)
            
            if distance < best_distance:
                best_distance = distance
                best_match = person_name
    
    # Return match if within threshold
    if best_match and best_distance <= threshold:
        return best_match
    
    return None


def _detect_and_recognize_faces(
    image: np.ndarray,
    dataset_embeddings: Dict[str, List[np.ndarray]],
    model_name: str,
    threshold: Optional[float] = None
) -> List[Dict]:
    """
    Detect faces in image and recognize them against dataset.
    
    Uses DeepFace.represent() which provides both face detection and embedding
    in a single call, including bounding box information.
    
    Args:
        image: Input image (BGR format)
        dataset_embeddings: Dictionary of person embeddings
        model_name: DeepFace model name
        threshold: Recognition threshold (uses model default if None)
        
    Returns:
        List of detection results, each containing:
        - 'bbox': (x, y, w, h) bounding box
        - 'name': Person name or 'Unknown'
        - 'confidence': Recognition confidence (1 - distance)
    """
    if threshold is None:
        threshold = MODEL_CONFIGS[model_name]["threshold"]
    
    # Use DeepFace.represent to get both detection and embedding
    # This returns a list of dicts, each with 'embedding' and 'facial_area'
    try:
        face_data = DeepFace.represent(
            img_path=image,
            model_name=MODEL_CONFIGS[model_name]["model"],
            detector_backend="retinaface",
            enforce_detection=False  # Don't fail if no faces found
        )
    except Exception as e:
        logger.error(f"Face detection/representation failed: {e}")
        return []
    
    # Handle case where represent returns single dict (one face) or list (multiple faces)
    if not face_data:
        logger.info("No faces detected in image")
        return []
    
    # Ensure face_data is a list
    if isinstance(face_data, dict):
        face_data = [face_data]
    
    results = []
    
    # Process each detected face
    for face_info in face_data:
        # Extract bounding box from facial_area
        if 'facial_area' not in face_info:
            logger.warning("Bounding box not found in face data, skipping face")
            continue
        
        facial_area = face_info['facial_area']
        x = int(facial_area['x'])
        y = int(facial_area['y'])
        w = int(facial_area['w'])
        h = int(facial_area['h'])
        
        # Get embedding
        embedding = np.array(face_info['embedding'])
        
        # Recognize face
        person_name = _recognize_face(embedding, dataset_embeddings, threshold)
        
        # Calculate confidence (inverse of normalized distance)
        if person_name:
            # Find the actual distance for confidence calculation
            best_distance = float('inf')
            for ref_embedding in dataset_embeddings[person_name]:
                distance = _compute_distance(embedding, ref_embedding)
                if distance < best_distance:
                    best_distance = distance
            
            # Normalize confidence: 1.0 when distance=0, 0.0 when distance=threshold
            confidence = max(0.0, min(1.0, 1.0 - (best_distance / threshold)))
        else:
            confidence = 0.0
        
        
        results.append({
            'bbox': (x, y, w, h),
            'name': person_name if person_name and confidence >= 0.1 else 'Unknown',
            'confidence': confidence
        })
    
    return results


def _draw_annotations(
    image: np.ndarray,
    detections: List[Dict]
) -> np.ndarray:
    """
    Draw bounding boxes and labels on image.
    
    Args:
        image: Input image (BGR format)
        detections: List of detection results
        
    Returns:
        Annotated image
    """
    annotated = image.copy()
    
    for det in detections:
        x, y, w, h = det['bbox']
        name = det['name']
        confidence = det['confidence']
        
        # Choose color based on recognition status
        color = COLOR_RECOGNIZED if name != 'Unknown' else COLOR_UNKNOWN
        
        # Draw bounding box
        cv2.rectangle(annotated, (x, y), (x + w, y + h), color, 2)
        
        # Prepare label text
        if name != 'Unknown':
            label = f"{name}"
        else:
            label = "Unknown"
        
        # Calculate text size and position
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.6
        thickness = 2
        (text_width, text_height), baseline = cv2.getTextSize(
            label, font, font_scale, thickness
        )
        
        # Draw text background
        cv2.rectangle(
            annotated,
            (x, y - text_height - baseline - 5),
            (x + text_width, y),
            color,
            -1
        )
        
        # Draw text
        cv2.putText(
            annotated,
            label,
            (x, y - baseline - 5),
            font,
            font_scale,
            COLOR_TEXT,
            thickness
        )
    
    return annotated


def recognize_attendance(
    group_image_path: str,
    dataset_dir: str,
    model_name: str = "ArcFace",
    threshold: Optional[float] = None,
    output_path: Optional[str] = None,
    verbose: bool = True
) -> Tuple[np.ndarray, List[str]]:
    """
    Main public API function for face recognition in group images.
    
    Detects faces in a group image, recognizes them against a dataset,
    and returns an annotated image with bounding boxes and names.
    
    Args:
        group_image_path: Path to the group photo
        dataset_dir: Directory containing person folders with reference images
        model_name: DeepFace model to use ("ArcFace", "Facenet512", or "VGG-Face")
        threshold: Recognition threshold (uses model default if None)
        output_path: Optional path to save annotated image (auto-generated if None)
        verbose: Whether to print summary to console
        
    Returns:
        Tuple containing:
        - annotated_image: OpenCV BGR image with bounding boxes and labels
        - present_people: List of unique recognized person names
        
    Raises:
        ValueError: If model_name is not supported or paths are invalid
        
    Example:
        >>> image, names = recognize_attendance(
        ...     "class_photo.jpg",
        ...     "dataset_faces",
        ...     model_name="ArcFace"
        ... )
        >>> print(f"Present: {names}")
    """
    # Validate model name
    if model_name not in MODEL_CONFIGS:
        raise ValueError(
            f"Unsupported model: {model_name}. "
            f"Supported models: {list(MODEL_CONFIGS.keys())}"
        )
    
    logger.info(f"Starting face recognition with model: {model_name}")
    
    # Load group image
    logger.info(f"Loading group image: {group_image_path}")
    group_image = _load_image(group_image_path)
    
    # Load dataset embeddings
    logger.info(f"Loading dataset from: {dataset_dir}")
    dataset_embeddings = _load_dataset_embeddings(dataset_dir, model_name)
    
    if not dataset_embeddings:
        raise ValueError(f"No valid embeddings found in dataset: {dataset_dir}")
    
    logger.info(f"Loaded embeddings for {len(dataset_embeddings)} persons")
    
    # Detect and recognize faces
    logger.info("Detecting and recognizing faces...")
    detections = _detect_and_recognize_faces(
        group_image,
        dataset_embeddings,
        model_name,
        threshold
    )
    
    # Extract unique recognized names
    present_people = sorted(set(
        det['name'] for det in detections if det['name'] != 'Unknown'
    ))
    
    # Draw annotations
    annotated_image = _draw_annotations(group_image, detections)
    
    # Save annotated image
    if output_path is None:
        output_path = f"annotated_{Path(group_image_path).stem}.jpg"
    
    cv2.imwrite(output_path, annotated_image)
    logger.info(f"Saved annotated image to: {output_path}")
    
    # Print summary if verbose
    if verbose:
        num_detected = len(detections)
        num_recognized = len(present_people)
        
        print("\n" + "="*50)
        print("FACE RECOGNITION SUMMARY")
        print("="*50)
        print(f"Model: {model_name}")
        print(f"Faces detected: {num_detected}")
        print(f"Faces recognized: {num_recognized}")
        if present_people:
            print(f"Present people: {', '.join(present_people)}")
        else:
            print("No recognized faces found")
        print(f"Annotated image saved to: {output_path}")
        print("="*50 + "\n")
    
    return annotated_image, present_people


def evaluate_models(
    group_image_path: str,
    dataset_dir: str,
    models: Optional[List[str]] = None
) -> None:
    """
    Evaluate multiple models and recommend the best one.
    
    Runs recognition with all specified models and compares performance.
    
    Args:
        group_image_path: Path to the group photo
        dataset_dir: Directory containing person folders
        models: List of models to evaluate (defaults to all supported)
    """
    if models is None:
        models = list(MODEL_CONFIGS.keys())
    
    print("\n" + "="*60)
    print("MODEL EVALUATION")
    print("="*60)
    
    results = []
    
    for model_name in models:
        print(f"\nEvaluating {model_name}...")
        try:
            # Run recognition (suppress individual summaries)
            group_image = _load_image(group_image_path)
            dataset_embeddings = _load_dataset_embeddings(dataset_dir, model_name)
            detections = _detect_and_recognize_faces(
                group_image,
                dataset_embeddings,
                model_name
            )
            
            # Extract results
            present_people = sorted(set(
                det['name'] for det in detections if det['name'] != 'Unknown'
            ))
            
            num_detected = len(detections)
            num_recognized = len(present_people)
            
            # Calculate average distance for recognized faces
            distances = []
            for det in detections:
                if det['name'] != 'Unknown':
                    # Reconstruct distance from confidence
                    # confidence = 1 - (distance / threshold)
                    # distance = (1 - confidence) * threshold
                    dist = (1 - det['confidence']) * MODEL_CONFIGS[model_name]["threshold"]
                    distances.append(dist)
            
            avg_distance = np.mean(distances) if distances else float('inf')
            
            # Draw and save annotated image
            annotated_image = _draw_annotations(group_image, detections)
            output_path = f"annotated_{model_name}_{Path(group_image_path).stem}.jpg"
            cv2.imwrite(output_path, annotated_image)
            
            results.append({
                'model': model_name,
                'detected': num_detected,
                'recognized': num_recognized,
                'avg_distance': avg_distance,
                'people': present_people
            })
            
            print(f"  ✓ Detected: {num_detected}, Recognized: {num_recognized}")
            
        except Exception as e:
            logger.error(f"Evaluation failed for {model_name}: {e}")
            results.append({
                'model': model_name,
                'error': str(e)
            })
    
    # Print comparison and recommendation
    print("\n" + "-"*60)
    print("COMPARISON RESULTS")
    print("-"*60)
    
    valid_results = [r for r in results if 'error' not in r]
    
    if not valid_results:
        print("No valid results to compare")
        return
    
    # Find best model (highest recognition rate, lowest distance)
    best_model = max(
        valid_results,
        key=lambda x: (x['recognized'] / max(x['detected'], 1), -x['avg_distance'])
    )
    
    print(f"\nRecommended model: {best_model['model']}")
    print(f"  - Recognition rate: {best_model['recognized']}/{best_model['detected']}")
    print(f"  - Average distance: {best_model['avg_distance']:.4f}")
    print(f"  - Recognized: {', '.join(best_model['people']) if best_model['people'] else 'None'}")
    
    print("\n" + "="*60 + "\n")


def recognize_students_from_group_photo(
    group_image: Union[str, np.ndarray],
    student_usernames: List[str],
    media_root: str,
    model_name: str = "ArcFace",
    threshold: Optional[float] = None
) -> List[str]:
    """
    Recognize students from a group photo.
    
    This function takes a group photo and a list of student usernames,
    loads their face embeddings from their dataset folders, and returns
    the list of recognized student usernames.
    
    Args:
        group_image: Path to group photo or numpy array (BGR format)
        student_usernames: List of student usernames to recognize
        media_root: Root directory where student images are stored (MEDIA_ROOT)
        model_name: DeepFace model to use ("ArcFace", "Facenet512", or "VGG-Face")
        threshold: Recognition threshold (uses model default if None)
        
    Returns:
        List of recognized student usernames (may be empty if no matches)
        
    Example:
        >>> recognized = recognize_students_from_group_photo(
        ...     "class_photo.jpg",
        ...     ["student1", "student2", "student3"],
        ...     "/path/to/media"
        ... )
        >>> print(f"Recognized: {recognized}")
    """
    # Validate model name
    if model_name not in MODEL_CONFIGS:
        raise ValueError(
            f"Unsupported model: {model_name}. "
            f"Supported models: {list(MODEL_CONFIGS.keys())}"
        )
    
    if threshold is None:
        threshold = MODEL_CONFIGS[model_name]["threshold"]
    
    logger.info(f"Recognizing students from group photo using model: {model_name}")
    logger.info(f"Looking for {len(student_usernames)} students")
    
    # Load group image
    if isinstance(group_image, str):
        logger.info(f"Loading group image from: {group_image}")
        group_image_array = _load_image(group_image)
    else:
        group_image_array = group_image
    
    # Build dataset embeddings from student folders
    # Each student has images in: media_root/images/{username}/dataset/
    dataset_embeddings = {}
    media_path = Path(media_root)
    
    for username in student_usernames:
        student_dataset_dir = media_path / 'images' / username / 'dataset'
        
        if not student_dataset_dir.exists():
            logger.warning(f"Dataset directory not found for {username}: {student_dataset_dir}")
            continue
        
        # Check if there are any images
        image_files = sorted(student_dataset_dir.glob("*.jpg")) + \
                     sorted(student_dataset_dir.glob("*.jpeg")) + \
                     sorted(student_dataset_dir.glob("*.png"))
        
        if not image_files:
            logger.warning(f"No images found for {username} in {student_dataset_dir}")
            continue
        
        logger.info(f"Loading embeddings for student: {username}")
        embeddings_list = []
        
        for img_path in image_files:
            cache_key = (str(media_root), model_name, username, str(img_path))
            
            # Check cache first
            if cache_key in _embedding_cache:
                embedding = _embedding_cache[cache_key]
                embeddings_list.append(embedding)
                logger.debug(f"Using cached embedding for {img_path.name}")
                continue
            
            try:
                # Generate embedding using DeepFace
                embedding_obj = DeepFace.represent(
                    img_path=str(img_path),
                    model_name=MODEL_CONFIGS[model_name]["model"],
                    detector_backend="retinaface",
                    enforce_detection=False
                )
                
                if embedding_obj:
                    if isinstance(embedding_obj, dict):
                        embedding = np.array(embedding_obj['embedding'])
                    else:
                        embedding = np.array(embedding_obj[0]['embedding'])
                    
                    # Cache the embedding
                    _embedding_cache[cache_key] = embedding
                    embeddings_list.append(embedding)
                    logger.debug(f"Loaded embedding from {img_path.name}")
                    
            except Exception as e:
                logger.warning(f"Failed to process {img_path} for {username}: {e}")
                continue
        
        if embeddings_list:
            dataset_embeddings[username] = embeddings_list
            logger.info(f"Loaded {len(embeddings_list)} embeddings for {username}")
        else:
            logger.warning(f"No valid embeddings found for {username}")
    
    if not dataset_embeddings:
        logger.warning("No valid embeddings found for any student")
        return []
    
    logger.info(f"Loaded embeddings for {len(dataset_embeddings)} students")
    
    # Detect and recognize faces in group photo
    logger.info("Detecting and recognizing faces in group photo...")
    detections = _detect_and_recognize_faces(
        group_image_array,
        dataset_embeddings,
        model_name,
        threshold
    )
    
    # Extract unique recognized usernames (exclude 'Unknown')
    recognized_usernames = sorted(set(
        det['name'] for det in detections 
        if det['name'] != 'Unknown' and det['name'] in student_usernames
    ))
    
    logger.info(f"Recognized {len(recognized_usernames)} students: {recognized_usernames}")
    
    return recognized_usernames