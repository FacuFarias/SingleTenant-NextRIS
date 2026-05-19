# -*- encoding: utf-8 -*-
"""
API Clínica Parque - Recepción de órdenes desde sistemas externos
Crea exámenes listos para redactar (isexecuted=1) con su reporte asociado.
"""

import uuid
from datetime import datetime
from flask import jsonify, request
import psycopg2
from apps.api import api_blueprint


def get_db_config():
    from apps.home.services import ConfigService
    return ConfigService.get_db_config()


def _generate_guid():
    return str(uuid.uuid4())


def _split_patient_name(full_name):
    parts = (full_name or '').strip().split(None, 1)
    name = parts[0] if parts else ''
    surname = parts[1] if len(parts) > 1 else ''
    return name, surname


def _find_or_create_patient(cursor, patient_id, patient_name):
    cursor.execute(
        "SELECT guid, name, surname FROM nextris.datapatient WHERE patientid = %s LIMIT 1",
        (patient_id,),
    )
    row = cursor.fetchone()
    if row:
        return row[0]

    name, surname = _split_patient_name(patient_name)
    guid = _generate_guid()
    cursor.execute(
        """
        INSERT INTO nextris.datapatient (guid, patientid, name, surname)
        VALUES (%s, %s, %s, %s)
        """,
        (guid, patient_id, name, surname),
    )
    return guid


def _find_equipment(cursor, machine):
    cursor.execute(
        "SELECT guid FROM nextris.isequipment WHERE UPPER(aetitle) = UPPER(%s) LIMIT 1",
        (machine,),
    )
    row = cursor.fetchone()
    if row:
        return row[0]

    cursor.execute(
        "SELECT guid FROM nextris.isequipment WHERE UPPER(description) = UPPER(%s) LIMIT 1",
        (machine,),
    )
    row = cursor.fetchone()
    return row[0] if row else None


def _next_sequence(cursor, prefix, column='admisionnumber'):
    cursor.execute(f"""
        SELECT COALESCE(MAX(CAST(SUBSTRING({column} FROM {len(prefix)+1}) AS INTEGER)), 0) + 1
        FROM nextris.tbexamination
        WHERE {column} LIKE %s
    """, (f'{prefix}%',))
    return cursor.fetchone()[0]


@api_blueprint.route('/clinicaparque/orders', methods=['POST'])
def receive_clinicaparque_orders():
    """
    Recibe órdenes de Clínica Parque y crea exámenes listos para redactar.

    POST /api/clinicaparque/orders
    Content-Type: application/json

    Body (una orden):
    {
        "patient_id": "12345",
        "patient_name": "Juan Pérez",
        "accession_number": "ACC-001",
        "machine": "CT-01",
        "procedure_id": "uuid-del-tipo-de-estudio"
    }

    Body (múltiples órdenes):
    [
        { "patient_id": "...", "patient_name": "...", "accession_number": "...", "machine": "...", "procedure_id": "..." },
        { "patient_id": "...", "patient_name": "...", "accession_number": "...", "machine": "...", "procedure_id": "..." }
    ]

    Campos:
      - patient_id          (requerido) - ID del paciente en el sistema externo
      - patient_name        (requerido) - Nombre completo del paciente
      - accession_number    (requerido) - Número de acceso / estudio
      - machine             (requerido) - AE Title o descripción del equipo
      - procedure_id        (requerido) - GUID del tipo de estudio (isstudytype)

    Response 200:
    {
        "success": true,
        "created": 2,
        "failed": 0,
        "results": [
            { "accession_number": "ACC-001", "examination_guid": "...", "report_guid": "...", "status": "created" },
            { "accession_number": "ACC-002", "examination_guid": "...", "report_guid": "...", "status": "created" }
        ],
        "errors": []
    }
    """
    try:
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({'success': False, 'message': 'JSON inválido o vacío'}), 400

        orders = payload if isinstance(payload, list) else [payload]

        if not orders:
            return jsonify({'success': False, 'message': 'Se requiere al menos una orden'}), 400

        db_config = get_db_config()
        if not db_config:
            return jsonify({'success': False, 'message': 'Error de configuración de base de datos'}), 500

        connection = psycopg2.connect(**db_config)
        cursor = connection.cursor()

        created = []
        errors = []

        for idx, order in enumerate(orders):
            accession = (order.get('accession_number') or '').strip()
            patient_id = (order.get('patient_id') or '').strip()
            patient_name = (order.get('patient_name') or '').strip()
            machine = (order.get('machine') or '').strip()
            procedure_id = (order.get('procedure_id') or '').strip()

            missing = []
            if not patient_id:
                missing.append('patient_id')
            if not patient_name:
                missing.append('patient_name')
            if not accession:
                missing.append('accession_number')
            if not machine:
                missing.append('machine')
            if not procedure_id:
                missing.append('procedure_id')

            if missing:
                errors.append({
                    'index': idx,
                    'accession_number': accession or None,
                    'error': f'Campos faltantes: {", ".join(missing)}',
                })
                continue

            try:
                cursor.execute(
                    "SELECT guid FROM nextris.tbexamination WHERE localacc = %s LIMIT 1",
                    (accession,),
                )
                if cursor.fetchone():
                    errors.append({
                        'index': idx,
                        'accession_number': accession,
                        'error': 'Ya existe un examen con ese accession_number',
                    })
                    continue

                patient_guid = _find_or_create_patient(cursor, patient_id, patient_name)

                equipment_guid = _find_equipment(cursor, machine)
                if not equipment_guid:
                    errors.append({
                        'index': idx,
                        'accession_number': accession,
                        'error': f'Equipo no encontrado: {machine}',
                    })
                    continue

                cursor.execute(
                    "SELECT guid FROM nextris.isstudytype WHERE guid = %s LIMIT 1",
                    (procedure_id,),
                )
                if not cursor.fetchone():
                    errors.append({
                        'index': idx,
                        'accession_number': accession,
                        'error': f'Tipo de estudio no encontrado: {procedure_id}',
                    })
                    continue

                cursor.execute(
                    "SELECT location_id FROM nextris.isequipment WHERE guid = %s LIMIT 1",
                    (equipment_guid,),
                )
                loc_row = cursor.fetchone()
                location_id = loc_row[0] if loc_row else None

                next_adm = _next_sequence(cursor, 'ADM', 'admisionnumber')
                adm_number = f'ADM{next_adm:06d}'

                exam_guid = _generate_guid()
                report_guid = _generate_guid()

                cursor.execute(
                    """
                    INSERT INTO nextris.tbexamination (
                        guid, idpatient, studytype_id, idequipment,
                        admisionnumber, localacc,
                        status, isexecuted, createdon, executedon,
                        location_id
                    ) VALUES (
                        %s, %s, %s, %s,
                        %s, %s,
                        'Executed', 1, NOW(), NOW(),
                        %s
                    )
                    """,
                    (
                        exam_guid, patient_guid, procedure_id, equipment_guid,
                        adm_number, accession,
                        location_id,
                    ),
                )

                cursor.execute(
                    """
                    INSERT INTO nextris.tbreport (
                        guid, idexamination, idpatient, admnumber, createdon, wassaved
                    ) VALUES (
                        %s, %s, %s, %s, NOW(), FALSE
                    )
                    """,
                    (report_guid, exam_guid, patient_guid, adm_number),
                )

                created.append({
                    'index': idx,
                    'accession_number': accession,
                    'examination_guid': exam_guid,
                    'report_guid': report_guid,
                    'admision_number': adm_number,
                    'status': 'created',
                })

            except Exception as order_err:
                errors.append({
                    'index': idx,
                    'accession_number': accession,
                    'error': str(order_err),
                })
                continue

        if created:
            connection.commit()

        cursor.close()
        connection.close()

        return jsonify({
            'success': True,
            'created': len(created),
            'failed': len(errors),
            'results': created,
            'errors': errors,
        }), 200 if created else 400

    except Exception as e:
        print(f"[API CLINICAPARQUE] Error: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500
