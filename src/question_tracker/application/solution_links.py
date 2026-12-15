"""Conservative filename suggestions and transactional PDF linking."""
import re
from collections import Counter, defaultdict

from question_tracker.application.library_service import AssociationError
from question_tracker.domain.library import DocumentType, FileAvailability, FileRole
from question_tracker.persistence.library_repository import LibraryRepository


def match_key(file):
    stem = file.relative_path.stem.casefold()
    stem = re.sub(r"[_\W]+", " ", stem)
    stem = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", stem)
    stem = re.sub(r"\b(?:mark\s*schemes?|solutions?|solns?|sols?|answers?|ms|"
                  r"questions?|examples?|problems?|sheets?|ps|past|papers?|exam|qp)\b", " ", stem)
    tokens = tuple(t.lstrip("0") or "0" if t.isdecimal() else t for t in stem.split())
    return (file.relative_path.parts[:2], tokens) if tokens else None


class SolutionLinks:
    def __init__(self, library):
        self.database = library.database
        self.main = {}
        self.links = defaultdict(list)
        with self.database.read() as db:
            db.execute("BEGIN")
            files = {f.id: f for f in LibraryRepository(db).list_files()}
            for sheet, file_id, role in db.execute(
                "SELECT question_set_id, file_id, role FROM question_set_files ORDER BY sort_order"
            ):
                if role == FileRole.MAIN.value:
                    self.main[sheet] = files[file_id]
                elif role == FileRole.REFERENCE.value:
                    self.links[sheet].append(file_id)
        self.solutions = {k: f for k, f in files.items() if f.document_type == DocumentType.SOLUTION}
        self.used = {key for ids in self.links.values() for key in ids}
        self.suggestions = {}
        keys = {s: match_key(f) for s, f in self.main.items() if f.availability == FileAvailability.PRESENT}
        frequency = Counter(keys.values())
        candidates = defaultdict(list)
        for file in self.solutions.values():
            if file.availability == FileAvailability.PRESENT:
                candidates[match_key(file)].append(file.id)
        for sheet, key in keys.items():
            if key and frequency[key] == 1 and len(candidates[key]) == 1:
                file_id = candidates[key][0]
                if not self.links.get(sheet) and file_id not in self.used:
                    self.suggestions[sheet] = file_id

    def apply(self, pairs, *, allow_multiple=False):
        """Only append confirmed links. Recheck each pair inside the write transaction."""
        with self.database.transaction() as db:
            repo = LibraryRepository(db)
            for sheet, file_id in pairs:
                file = repo.get_file(file_id)
                if not file or file.document_type != DocumentType.SOLUTION or file.availability != FileAvailability.PRESENT:
                    raise AssociationError("Select an available solution PDF.")
                if not repo.file_ids_for_question_set(sheet, FileRole.MAIN):
                    raise AssociationError("The sheet is no longer available.")
                current = repo.file_ids_for_question_set(sheet, FileRole.REFERENCE)
                if file_id in current:
                    continue
                if not allow_multiple and (current or repo.question_set_ids_for_file(file_id, FileRole.REFERENCE)):
                    raise AssociationError("A sheet or solution already has a link. Enable multiple links to share it.")
                repo.add_association(sheet, file_id, FileRole.REFERENCE, repo.next_reference_order(sheet))
