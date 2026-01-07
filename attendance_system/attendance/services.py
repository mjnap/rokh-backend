from users.models import CustomUser
from .models import Classroom, ClassMembership, AttendanceRecord


class InstructorStudentService:
    """
    Service class to handle business logic for instructor student data retrieval.
    """

    @staticmethod
    def get_students_with_shared_courses(instructor):
        """
        Get all students who share at least one course with the instructor.
        Returns students with their course attendance data.
        
        Args:
            instructor: CustomUser instance with role=TEACHER
            
        Returns:
            List of dictionaries with student data and course attendance
        """
        # Get all classrooms taught by this instructor
        instructor_classrooms = Classroom.objects.filter(teacher=instructor)
        
        if not instructor_classrooms.exists():
            return []
        
        # Get all approved memberships for these classrooms
        memberships = ClassMembership.objects.filter(
            classroom__in=instructor_classrooms,
            is_approved=True
        ).select_related('student', 'classroom')
        
        # Group by student and collect their courses
        student_data = {}
        
        for membership in memberships:
            student = membership.student
            classroom = membership.classroom
            
            # Skip if student is not actually a student
            if student.role != CustomUser.STUDENT:
                continue
            
            student_id = str(student.id)
            
            if student_id not in student_data:
                student_data[student_id] = {
                    'student': student,
                    'courses': []
                }
            
            # Calculate attendance for this course
            attendance_records = AttendanceRecord.objects.filter(
                membership=membership
            )
            
            presence_count = attendance_records.filter(is_present=True).count()
            absence_count = attendance_records.filter(is_present=False).count()
            
            student_data[student_id]['courses'].append({
                'name': classroom.name,
                'presence': presence_count,
                'absence': absence_count
            })
        
        # Convert to list format and calculate total presence for sorting
        result = []
        for student_id, data in student_data.items():
            student = data['student']
            courses = data['courses']
            
            # Calculate total presence across all courses
            total_presence = sum(course['presence'] for course in courses)
            total_absence = sum(course['absence'] for course in courses)
            
            result.append({
                'student': student,
                'courses': courses,
                'total_presence': total_presence,
                'total_absence': total_absence
            })
        
        # Sort by total presence (descending), then by fewer absences, then alphabetically by name
        result.sort(key=lambda x: (
            -x['total_presence'],  # Descending: most present first
            x['total_absence'],     # Ascending: fewer absences first
            x['student'].name.lower()  # Alphabetical by name
        ))
        
        return result

