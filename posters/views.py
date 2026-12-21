from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import ensure_csrf_cookie
from django.conf import settings
from django.db import connection
from django.utils import timezone
from pathlib import Path
from urllib.parse import urlparse
import json
import os
from PIL import Image, UnidentifiedImageError
from .models import StudentPlacement, BUNDLED_STUDENT_PHOTOS

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

def _safe_int(value, default=0):
    try:
        return int(value) if value not in (None, '') else default
    except (TypeError, ValueError):
        return default

def _validate_photo_upload(photo_file):
    """Validate uploaded photo size, extension, and image integrity before storing."""
    if not photo_file:
        return None
    if photo_file.size > MAX_UPLOAD_BYTES:
        return 'Photo is too large. Maximum allowed size is 10 MB.'
    ext = Path(photo_file.name or '').suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        return f'Unsupported image format "{ext or "unknown"}". Please upload JPG, PNG, WEBP, or GIF.'
    content_type = getattr(photo_file, 'content_type', '') or ''
    if content_type and not content_type.startswith('image/'):
        return 'Uploaded file must be a valid image.'
    try:
        pos = photo_file.tell()
    except Exception:
        pos = 0
    try:
        img = Image.open(photo_file)
        img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError):
        return 'Uploaded file is not a valid or readable image.'
    finally:
        try:
            photo_file.seek(pos)
        except Exception:
            pass
    return None

def _extract_cloudinary_public_id(photo_url):
    """Extract Cloudinary public_id from a https://res.cloudinary.com/... URL for safe cleanup."""
    if not photo_url or 'res.cloudinary.com' not in photo_url:
        return None
    try:
        path = urlparse(photo_url).path
        marker = '/image/upload/'
        if marker not in path:
            return None
        after = path.split(marker, 1)[1]
        parts = after.split('/')
        # Strip optional version segment like v1700000000
        if parts and parts[0].startswith('v') and parts[0][1:].isdigit():
            parts = parts[1:]
        if not parts:
            return None
        public_path = '/'.join(parts)
        return str(Path(public_path).with_suffix('')).replace('\\', '/')
    except Exception:
        return None

def _cleanup_old_photo(old_photo_name, old_photo_url, keep_bundled=True):
    """Delete replaced/deleted non-bundled photos so storage stays clean over time."""
    if keep_bundled and old_photo_name in BUNDLED_STUDENT_PHOTOS:
        return
    if old_photo_url and 'res.cloudinary.com' in old_photo_url and getattr(settings, 'CLOUDINARY_ACTIVE', False):
        public_id = _extract_cloudinary_public_id(old_photo_url)
        if public_id:
            try:
                import cloudinary.uploader
                cloudinary.uploader.destroy(public_id, resource_type='image', invalidate=True)
            except Exception:
                pass
        return
    if old_photo_name and old_photo_name not in BUNDLED_STUDENT_PHOTOS:
        local_path = Path(settings.MEDIA_ROOT) / old_photo_name
        try:
            if local_path.is_file():
                local_path.unlink()
        except Exception:
            pass

def _sync_cloud_photo_url(student):
    if not student.photo:
        return
    url = student.photo.url
    if url.startswith('http://res.cloudinary.com/'):
        url = url.replace('http://res.cloudinary.com/', 'https://res.cloudinary.com/', 1)
    if url.startswith(('http://', 'https://')):
        student.photo_url = url
        student.save(update_fields=['photo_url'])
    else:
        # Clear any stale external URL so local/new photo serves cleanly
        student.photo_url = None
        student.save(update_fields=['photo_url'])

def api_health(request):
    db_engine = connection.settings_dict.get('ENGINE', '')
    storage_backend = settings.STORAGES.get('default', {}).get('BACKEND', '')
    is_persistent_db = 'sqlite' not in db_engine.lower()
    is_cloudinary_active = bool(getattr(settings, 'CLOUDINARY_ACTIVE', False))

    student_count = None
    draft_count = None
    cloudinary_photo_count = None
    db_error = None
    try:
        student_count = StudentPlacement.objects.count()
        draft_count = StudentPlacement.objects.filter(is_draft=True).count()
        cloudinary_photo_count = StudentPlacement.objects.filter(
            photo_url__startswith='https://res.cloudinary.com/'
        ).count()
    except Exception as exc:
        db_error = f'{type(exc).__name__}: {exc}'

    return JsonResponse({
        'status': 'ok' if db_error is None else 'error',
        'db_engine': db_engine,
        'is_persistent_db': is_persistent_db,
        'database_url_present': bool(os.environ.get('DATABASE_URL', '').strip()),
        'database_url_warning': getattr(settings, 'DATABASE_URL_WARNING', None),
        'db_error': db_error,
        'storage_backend': storage_backend,
        'is_cloudinary_active': is_cloudinary_active,
        'cloudinary_url_present': bool(os.environ.get('CLOUDINARY_URL', '').strip()),
        'cloudinary_init_error': getattr(settings, 'CLOUDINARY_INIT_ERROR', None),
        'student_count': student_count,
        'draft_count': draft_count,
        'cloudinary_photo_count': cloudinary_photo_count,
    })

def api_backup_students(request):
    """Download a JSON backup of all student placement records for office archiving."""
    qs = StudentPlacement.objects.all().order_by('id')
    records = []
    for s in qs:
        records.append({
            'id': s.id,
            'name': s.name,
            'placement_type': s.placement_type,
            'company': s.company,
            'designation': s.designation,
            'qual1': s.qual1,
            'qual2': s.qual2,
            'college1': s.college1,
            'college2': s.college2,
            'training': s.training,
            'highlight_text': s.highlight_text,
            'color_theme': s.color_theme,
            'poster_style': s.poster_style,
            'photo_name': s.photo.name if s.photo else None,
            'photo_url': s.get_photo_url(),
            'photo_scale': s.photo_scale,
            'photo_pos_x': s.photo_pos_x,
            'photo_pos_y': s.photo_pos_y,
            'is_draft': s.is_draft,
            'created_at': s.created_at.isoformat() if s.created_at else None,
            'updated_at': s.updated_at.isoformat() if s.updated_at else None,
        })
    payload = {
        'exported_at': timezone.now().isoformat(),
        'count': len(records),
        'students': records,
    }
    stamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    response = HttpResponse(
        json.dumps(payload, indent=2, ensure_ascii=False),
        content_type='application/json; charset=utf-8',
    )
    response['Content-Disposition'] = f'attachment; filename="agenticx_posters_backup_{stamp}.json"'
    return response

@ensure_csrf_cookie
@xframe_options_sameorigin
def poster_studio(request):
    students = StudentPlacement.objects.all().order_by('-created_at')
    edit_id = request.GET.get('edit')
    active_student = None
    if edit_id:
        active_student = StudentPlacement.objects.filter(pk=edit_id).first()
    # Always open the site in fresh "New Poster" mode unless ?edit=<id> is provided
    is_new = active_student is None

    context = {
        'students': students,
        'active_student': active_student,
        'is_new': is_new,
    }
    return render(request, 'posters/index.html', context)

@ensure_csrf_cookie
def manage_posters(request):
    students = StudentPlacement.objects.all().order_by('-created_at')
    published_count = students.filter(is_draft=False).count()
    drafts_count = students.filter(is_draft=True).count()
    context = {
        'students': students,
        'published_count': published_count,
        'drafts_count': drafts_count,
    }
    return render(request, 'posters/manage.html', context)

def api_get_students(request):
    qs = StudentPlacement.objects.all().order_by('-created_at')
    
    data = []
    for s in qs:
        data.append({
            'id': s.id,
            'name': s.name,
            'company': s.company,
            'designation': s.designation,
            'qual1': s.qual1,
            'qual2': s.qual2,
            'college1': s.college1,
            'college2': s.college2,
            'training': s.training,
            'highlight_text': s.highlight_text,
            'color_theme': s.color_theme,
            'poster_style': s.poster_style,
            'is_draft': s.is_draft,
            'photo_scale': s.photo_scale,
            'photo_pos_x': s.photo_pos_x,
            'photo_pos_y': s.photo_pos_y,
            'photo_url': s.get_photo_url(),
        })
    return JsonResponse({'students': data})

def api_create_student(request):
    if request.method == 'POST':
        name = request.POST.get('name', 'STUDENT NAME')
        company = request.POST.get('company', 'Company')
        designation = request.POST.get('designation', '')
        qual1 = request.POST.get('qual1', '')
        qual2 = request.POST.get('qual2', '')
        college1 = request.POST.get('college1', '')
        college2 = request.POST.get('college2', '')
        training = request.POST.get('training', '')
        highlight_text = request.POST.get('highlight_text', 'PLACED')
        color_theme = request.POST.get('color_theme', 'royal')
        poster_style = request.POST.get('poster_style', 'stacked')
        is_draft = request.POST.get('is_draft', 'false').lower() == 'true'
        photo_scale = _safe_int(request.POST.get('photo_scale'), 100)
        photo_pos_x = _safe_int(request.POST.get('photo_pos_x'), 0)
        photo_pos_y = _safe_int(request.POST.get('photo_pos_y'), 0)
        photo_file = request.FILES.get('photo')

        if photo_file:
            validation_err = _validate_photo_upload(photo_file)
            if validation_err:
                return JsonResponse({'status': 'error', 'error': validation_err}, status=400)

        try:
            student = StudentPlacement(
                name=name,
                company=company,
                designation=designation,
                qual1=qual1,
                qual2=qual2,
                college1=college1,
                college2=college2,
                training=training,
                highlight_text=highlight_text,
                color_theme=color_theme,
                poster_style=poster_style,
                is_draft=is_draft,
                photo_scale=photo_scale,
                photo_pos_x=photo_pos_x,
                photo_pos_y=photo_pos_y,
            )

            if photo_file:
                student.photo = photo_file

            student.save()

            if photo_file:
                _sync_cloud_photo_url(student)
        except Exception as exc:
            return JsonResponse({
                'status': 'error',
                'error': f'{type(exc).__name__}: {exc}',
            }, status=500)

        return JsonResponse({
            'status': 'success',
            'id': student.id,
            'name': student.name,
            'company': student.company,
            'designation': student.designation,
            'qual1': student.qual1,
            'qual2': student.qual2,
            'college1': student.college1,
            'college2': student.college2,
            'training': student.training,
            'highlight_text': student.highlight_text,
            'color_theme': student.color_theme,
            'is_draft': student.is_draft,
            'photo_scale': student.photo_scale,
            'photo_pos_x': student.photo_pos_x,
            'photo_pos_y': student.photo_pos_y,
            'photo_url': student.get_photo_url()
        })
    return JsonResponse({'error': 'POST required'}, status=400)

def api_update_student(request, student_id):
    if request.method == 'POST':
        student = get_object_or_404(StudentPlacement, pk=student_id)
        old_photo_name = student.photo.name if student.photo else None
        old_photo_url = student.photo_url

        student.name = request.POST.get('name', student.name)
        student.company = request.POST.get('company', student.company)
        student.designation = request.POST.get('designation', student.designation)
        student.qual1 = request.POST.get('qual1', student.qual1)
        student.qual2 = request.POST.get('qual2', student.qual2)
        student.college1 = request.POST.get('college1', student.college1)
        student.college2 = request.POST.get('college2', student.college2)
        if 'training' in request.POST:
            student.training = request.POST.get('training', '').strip()
        else:
            student.training = request.POST.get('training', student.training)
        student.highlight_text = request.POST.get('highlight_text', student.highlight_text)
        student.color_theme = request.POST.get('color_theme', student.color_theme)
        
        if 'is_draft' in request.POST:
            student.is_draft = request.POST.get('is_draft', 'false').lower() == 'true'
        if 'photo_scale' in request.POST:
            student.photo_scale = _safe_int(request.POST.get('photo_scale'), student.photo_scale)
        if 'photo_pos_x' in request.POST:
            student.photo_pos_x = _safe_int(request.POST.get('photo_pos_x'), student.photo_pos_x)
        if 'photo_pos_y' in request.POST:
            student.photo_pos_y = _safe_int(request.POST.get('photo_pos_y'), student.photo_pos_y)
        
        photo_file = request.FILES.get('photo')
        if photo_file:
            validation_err = _validate_photo_upload(photo_file)
            if validation_err:
                return JsonResponse({'status': 'error', 'error': validation_err}, status=400)
        try:
            if photo_file:
                student.photo = photo_file

            student.save()

            if photo_file:
                _sync_cloud_photo_url(student)
                # Clean up replaced non-bundled image after new upload succeeds
                new_photo_name = student.photo.name if student.photo else None
                if old_photo_name != new_photo_name or old_photo_url != student.photo_url:
                    _cleanup_old_photo(old_photo_name, old_photo_url)
        except Exception as exc:
            return JsonResponse({
                'status': 'error',
                'error': f'{type(exc).__name__}: {exc}',
            }, status=500)

        return JsonResponse({
            'status': 'success',
            'id': student.id,
            'name': student.name,
            'company': student.company,
            'designation': student.designation,
            'qual1': student.qual1,
            'qual2': student.qual2,
            'college1': student.college1,
            'college2': student.college2,
            'training': student.training,
            'highlight_text': student.highlight_text,
            'color_theme': student.color_theme,
            'is_draft': student.is_draft,
            'photo_scale': student.photo_scale,
            'photo_pos_x': student.photo_pos_x,
            'photo_pos_y': student.photo_pos_y,
            'photo_url': student.get_photo_url()
        })
    return JsonResponse({'error': 'POST required'}, status=400)

def api_delete_student(request, student_id):
    if request.method in ['POST', 'DELETE']:
        student = get_object_or_404(StudentPlacement, pk=student_id)
        s_id = student.id
        s_name = student.name
        old_photo_name = student.photo.name if student.photo else None
        old_photo_url = student.photo_url
        student.delete()
        _cleanup_old_photo(old_photo_name, old_photo_url)
        return JsonResponse({
            'status': 'success',
            'id': s_id,
            'message': f'Deleted {s_name}'
        })
    return JsonResponse({'error': 'POST or DELETE required'}, status=400)

def download_poster_backend(request, student_id):
    # Ensure direct /download/<id>/ links always render the exact official studio poster template
    student = get_object_or_404(StudentPlacement, pk=student_id)
    fmt = request.GET.get('format', 'png').lower()
    if fmt not in ('png', 'pdf'):
        fmt = 'png'
    return redirect(f'/?edit={student.id}&autoexport={fmt}')
