from django.urls import path
from .views import *

urlpatterns = [
    path('teacher/create/', ClassroomCreateView.as_view(), name='create-classroom'),
    path('teacher/mine/', TeacherMyClassroomsView.as_view(), name='teacher-classrooms'),
    path('teacher/details/', TeacherDetailsView.as_view(), name='teacher-details'),
    path('teacher/students/', InstructorStudentsView.as_view(), name='instructor-students'),
    path('student/mine/', StudentMyClassroomsView.as_view(), name='student-classrooms'),
    path('student/details/', StudentDetailsView.as_view(), name='student-details'),
    path('student/join/', JoinClassRequestView.as_view(), name='join-class'),
    path('approve/<int:pk>/', ApproveMembershipView.as_view(), name='approve-member'),
    path('<int:classroom_id>/add-student/', AddStudentToClassView.as_view(), name='add-student-to-class'),
    path('<int:classroom_id>/attendance/', AttendanceListView.as_view(), name='attendance-list'),
    path('<int:classroom_id>/participants/', ClassParticipantsView.as_view(), name='class-participants'),
    path('<int:classroom_id>/attendance/group-photo/', GroupPhotoAttendanceView.as_view(), name='group-photo-attendance'),
    path('<int:classroom_id>/registered-days/', ClassRegisteredDaysView.as_view(), name='class-registered-days'),
]
