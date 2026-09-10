import os
import json
import threading
import shutil
from uuid import uuid4
from loguru import logger
from typing import Optional, BinaryIO, Union, Callable
from pydantic import BaseModel
from storage.generic import GenericStorage
from schema import *
from storage.filepath import (
    FILEPATH_TEMPLATES,
    ROOT_PATH_TEMPLATES,
    IMAGE_FILE_EXTENSIONS,
    cls_to_filepath,
    obj_to_filepath,
    obj_to_rootpath,
    obj_to_path,
    obj_to_imagepath,
    obj_to_reference_path,
    extract_format_keys,
    template_to_filepath,
    get_basenames,
    generate_unique_id,
    get_object_id_field_name,
    )




# one writer at a time in-process; unique tmp names so cross-thread and
# cross-process writers can never tear each other's files
_WRITE_LOCK = threading.Lock()



# ---------------------------------------------------------------------------
# THE PROSE LIVES IN MARKDOWN (the author's ruling): long-form text — the
# scripts, scene manuscripts, render briefs and asset canon — is stored as
# a sidecar .md file beside the object's JSON, so external editors and git
# diffs see prose, never escaped strings.  The JSON REFERENCES the sidecar
# — the field holds the .md filename ("" for emptied words, null for an
# optional brief never begun); the sidecar is the ONLY source of words on
# read — no dual reads.  Structured specs (style definitions, shot lists
# nested inside setting.json) and one-line labels (names, beats) stay in
# the record.
# ---------------------------------------------------------------------------
SIDECAR_FIELDS: dict[str, dict[str, str]] = {
    "Issue":            {"story": "story.md"},
    "Story":            {"text": "story.md"},
    "SceneModel":       {"story": "scene.md", "blocking": "blocking.md"},
    "Panel":            {"description": "brief.md"},
    "Cover":            {"description": "brief.md"},
    "Insert":           {"description": "brief.md", "page_text": "page-text.md"},
    "ArtBoard":         {"description": "brief.md"},
    "Publisher":        {"description": "description.md", "logo": "logo.md"},
    "Series":           {"description": "description.md"},
    "Setting":          {"description": "description.md"},
    "CharacterModel":   {"description": "description.md"},
    "CharacterVariant": {"description": "description.md", "appearance": "appearance.md",
                         "attire": "attire.md", "behavior": "behavior.md"},
    "PropAsset":        {"description": "description.md"},
    "Outfit":           {"description": "description.md"},
}


def _write_sidecars(cls_name: str, obj_dir: str, payload: dict, base_path: str) -> dict:
    """Prose fields leave the payload for their .md sidecars (atomic
    write); emptied prose retires its sidecar to the wastebasket.  The
    JSON keeps ''. """
    fields = SIDECAR_FIELDS.get(cls_name)
    if not fields:
        return payload
    for field, fname in fields.items():
        raw = payload.get(field)
        text = raw or ""
        path = os.path.join(obj_dir, fname)
        if text.strip():
            tmp = f"{path}.{uuid4().hex[:8]}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            # the JSON REFERENCES the sidecar: the field names the file
            # that holds the words
            payload[field] = fname
        else:
            if os.path.exists(path):
                # emptied words are still words — they wait in the wastebasket
                from storage.trash import soft_delete
                soft_delete(str(base_path), path,
                            note=f"the emptied {fname} of a {cls_name.lower()}")
            # a never-begun optional brief stays None (the UI offers 'add',
            # not 'edit'); written-then-emptied keeps the '' placeholder
            payload[field] = None if raw is None else ""
    return payload


def _read_sidecars(cls_name: str, obj_dir: str, payload: dict) -> dict:
    """Prose fields fill from their .md sidecars — a missing file reads
    as empty (a co-author may have deleted it in their editor).  Any
    other read failure RAISES: silently blanking the field would let
    the next save destroy the real sidecar."""
    fields = SIDECAR_FIELDS.get(cls_name)
    if not fields:
        return payload
    for field, fname in fields.items():
        path = os.path.join(obj_dir, fname)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                payload[field] = f.read()
        else:
            # no words: a dangling reference or inline leftover reads as
            # empty; only the JSON's null-ness passes through (structure,
            # not prose — it keeps optional briefs offering 'add')
            payload[field] = None if payload.get(field) is None else ""
    return payload


def backup_object_files(base_path: str, filepath: str, cls_name: str, note: str) -> None:
    """Pre-mutation insurance for an object record AND its prose: the
    JSON and any sidecars go to the wastebasket as paired entries."""
    from storage.trash import soft_backup
    if os.path.exists(filepath):
        soft_backup(str(base_path), filepath, note=note)
    for sname in (SIDECAR_FIELDS.get(cls_name) or {}).values():
        sc = os.path.join(os.path.dirname(filepath), sname)
        if os.path.exists(sc):
            soft_backup(str(base_path), sc, note=f"{note} (the prose)")


def migrate_house_prose(base_path: str) -> int:
    """ONE-TIME per house: move inline prose out of existing JSON into
    markdown sidecars.  Raw-JSON pass (never through model reads, which
    are sidecar-only).  Idempotent; returns the number of files touched.
    Walks the wastebasket too — a pre-ruling delete must come back
    speaking sidecar when it is restored.  Skips .git only."""
    NAME_TO_CLS = {"issue.json": "Issue", "story.json": "Story",
                   "scene.json": "SceneModel", "panel.json": "Panel",
                   "cover.json": "Cover", "insert.json": "Insert",
                   "artboard.json": "ArtBoard", "publisher.json": "Publisher",
                   "series.json": "Series", "setting.json": "Setting",
                   "character.json": "CharacterModel",
                   "variant.json": "CharacterVariant",
                   "prop.json": "PropAsset", "outfit.json": "Outfit"}
    moved = 0
    base_path = str(base_path)
    for root, dirs, files in os.walk(base_path, followlinks=False):
        dirs[:] = [d for d in dirs if d not in (".git", ".queue", "exports")]
        for fn in files:
            cls_name = NAME_TO_CLS.get(fn)
            if not cls_name:
                continue
            p = os.path.join(root, fn)
            try:
                with open(p) as f:
                    d = json.load(f)
            except (json.JSONDecodeError, OSError) as ex:
                logger.warning(f"prose migration cannot read {p} ({ex}) — "
                               f"leaving it as it stands")
                continue
            dirty = False
            for field, sname in SIDECAR_FIELDS[cls_name].items():
                raw = d.get(field)
                sc = os.path.join(root, sname)
                has_sc = os.path.exists(sc)
                if raw and raw.strip() and raw != sname and not has_sc:
                    # pre-ruling inline words move to their sidecar
                    tmp = f"{sc}.{uuid4().hex[:8]}.tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write(raw)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, sc)
                    has_sc = True
                # the JSON references the sidecar by name; '' marks emptied
                # words (or a dangling reference), null a brief never begun
                want = sname if has_sc else (None if raw is None else "")
                if raw != want:
                    d[field] = want
                    dirty = True
            if dirty:
                tmp = f"{p}.{uuid4().hex[:8]}.tmp"
                with _WRITE_LOCK:
                    with open(tmp, "w") as f:
                        f.write(json.dumps(d, indent=2))
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, p)
                moved += 1
    return moved


class LocalStorage(GenericStorage):

    def __init__(self, base_path: str):
        super().__init__()
        self.base_path = base_path
        if not os.path.exists(self.base_path):
            os.makedirs(self.base_path)

    def _rewrite_locators(self, tree, outbound: bool):
        """EVERY HOUSE SELF-CONTAINED: repos store locators relative to
        their OWN root ('data/series/…'); the studio's runtime form is
        'data/<slug>/series/…' (the house's mount).  Translation happens
        HERE, at the JSON boundary, and nowhere else — a generic walk over
        the tree so every image field, named or nested, is covered.
        Identity when base_path == 'data' (the legacy single-root layout).
        """
        base = str(self.base_path)
        if base == "data":
            return tree
        prefix_in = "data" + os.sep
        prefix_out = base + os.sep

        def fix(s: str) -> str:
            if outbound:
                if s.startswith(prefix_out):
                    return "data" + s[len(base):]
                return s
            if s.startswith(prefix_in) and not s.startswith(prefix_out):
                return base + s[len("data"):]
            return s

        def walk(node):
            if isinstance(node, str):
                return fix(node)
            if isinstance(node, list):
                return [walk(v) for v in node]
            if isinstance(node, dict):
                return {k: walk(v) for k, v in node.items()}
            return node

        return walk(tree)

    def create_object(self, data: BaseModel, overwrite: bool=False) -> str:
        """
        Create a new object in the specified path with the given data.   This new object will
        be assigned a unique ID, and will be stored in a file using the object's 
        FILEPATH_TEMPLATE.

        Args:
            data (BaseModel): The data to create the object with.   Strictly speaking, this
            should be an instance of a class that has a primary_key, parent_key and id 
            property.

        Returns:
            str: The unique ID of the created object.
        """
        logger.trace(f"creating {data.__class__.__name__} with data: {data.model_dump()}")

        # Determine the root path of the object by using the appropriate path templates.
        # If the object is not a valid class, then this method throws an error.
        rootpath = obj_to_rootpath(data, base_path=self.base_path)

        # Verify that the rootpath exists and is a directory.   If it does not exist, then
        # create it.   If it exists but is not a directory, then raise an error.
        if not os.path.exists(rootpath):
            os.makedirs(rootpath)        
        if not os.path.isdir(rootpath):
            raise NotADirectoryError(f"Path {rootpath} is not a directory.")
        
        # Get the object's identifier field name.   This field will need to be set to ensure
        # That the primary key is globally unique.   If the field is not found then raise
        # an error.
        id_field = get_object_id_field_name(data)
        if id_field is None:
            msg = f"Object {data.__class__.__name__} does not have an identifier field."
        if not hasattr(data, id_field):
            msg = f"Object {data.__class__.__name__} does not have an id field named {id_field}."
            logger.error(msg)
            raise ValueError(msg)

        # If we get here, we know that the rootpath exists and is a directory, and that the
        # object has an identifier field.   We can now generate a unique ID for the object
        # and set the id field to that ID.   
        if not overwrite:
            obj_id = generate_unique_id(path=rootpath, create_folder=True)
            setattr(data, id_field, obj_id)  # Set the id field to the generated unique ID
        else:
            obj_id = getattr(data, id_field)
        
        filepath = obj_to_filepath(data, base_path=self.base_path)  # This will raise an error if the object is not valid
        parent_path = os.path.dirname(filepath)
        # make sure that file's folder exists
        if not os.path.exists(parent_path):
            os.makedirs(os.path.dirname(filepath))
        if not os.path.isdir(parent_path):
            raise NotADirectoryError(f"Path {parent_path} is not a directory.")

        # ATOMIC WRITE: the JSON lands whole or not at all — a crash
        # mid-write must never truncate the author's work
        logger.debug(f"Writing object {data.__class__.__name__} to file {filepath}")
        from uuid import uuid4 as _uuid4
        tmp = f"{filepath}.{_uuid4().hex[:8]}.tmp"
        with _WRITE_LOCK:
            with open(tmp, 'w') as f:
                _payload = self._rewrite_locators(json.loads(data.model_dump_json()), outbound=True)
                _payload = _write_sidecars(data.__class__.__name__,
                                           os.path.dirname(filepath), _payload,
                                           base_path=str(self.base_path))
                f.write(json.dumps(_payload, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, filepath)

        # sync the parent folder
        fs_dir = os.open(parent_path, os.O_DIRECTORY)
        os.fsync(fs_dir)
        os.close(fs_dir)

        # Return the unique ID of the created object.
        return obj_id

    def read_object(self, cls: BaseModel, primary_key: dict[str,str]={}) -> Optional[BaseModel]:
        """
        Read an object from a file and return it as an instance of the specified class.

        Args:
            cls (BaseModel): The class to which the object should be converted.
            primary_key (dict[str,str]): The primary key of the object to read.   This is used to
              construct the filepath to the object.
        """
        logger.trace(f"Reading {cls.__name__} object with primary key: {primary_key}")
        filepath = cls_to_filepath(cls=cls, pk=primary_key, base_path=self.base_path)


        if not os.path.exists(filepath):
            logger.debug(f"File {filepath} does not exist. Returning None.")
            return None
        
        if not os.path.isfile(filepath):
            logger.error(f"Path {filepath} is not a file.")
            raise FileNotFoundError(f"Path {filepath} is not a file.")
        
        with open(filepath, 'r') as f:
            # sidecars fill BEFORE the locator rewrite so prose passes the
            # same inbound translation the rest of the payload does (writes
            # extract it AFTER the outbound pass — symmetric)
            data = _read_sidecars(cls.__name__, os.path.dirname(filepath), json.load(f))
            data = self._rewrite_locators(data, outbound=False)
            f.flush()
            os.fsync(f.fileno())

        # sync the parent folder
        parent_path = os.path.dirname(filepath)
        fs_dir = os.open(parent_path, os.O_DIRECTORY)
        os.fsync(fs_dir)
        os.close(fs_dir)

        try: 
            return cls.model_validate(data)
        except Exception as e:
            msg = f"Failed to validate: {e}"
            logger.error(msg)
            raise

    def read_all_objects(self, cls: BaseModel, primary_key: dict[str,str] = {}, order_by: Optional[Union[str, Callable[[BaseModel], str]]] = None) -> list[BaseModel]:
        """
        Read all objects from a directory and return them as a list of instances of the specified class.
        
        Args:
            cls (BaseModel): The class to which the objects should be converted.
            primary_key (dict[str,str]): The primary key of the parent object (if any).   This is used to
              construct the filepath to the object.
        """
        logger.trace(f"Reading all {cls.__name__} objects relative to primary key {primary_key}")
        # Determine the root path and filepath template for the class
        rootpath_template = ROOT_PATH_TEMPLATES.get(cls.__name__, None)
        filepath_template = FILEPATH_TEMPLATES.get(cls.__name__, None)
        if rootpath_template is None:
            msg = f"Root path template for class {cls.__name__} not found."
            logger.error(msg)
            raise ValueError(msg)
        if filepath_template is None:
            msg = f"Filepath template for class {cls.__name__} not found."
            logger.error(msg)
            raise ValueError(msg)
        rootpath_template: str = rootpath_template
        filepath_template: str = filepath_template

        # There should be exactly one key that is in the filepath template that is not
        # in the primary key.   We need to know which key is missing so that we can
        # Can populate that with the correct value later.
        rootpath_keys = extract_format_keys(rootpath_template)
        filepath_keys = extract_format_keys(filepath_template)
        missing_keys = filepath_keys - rootpath_keys

        if len(missing_keys) != 1:
            msg = f"Expected exactly one missing key in the rootpath template {rootpath_template} for class {cls.__name__}.   Found {len(missing_keys)} missing keys: {missing_keys}."
            logger.error(msg)
            raise ValueError(msg)
        missing_key = list(missing_keys)[0]

        rootpath = template_to_filepath(template=rootpath_template, pk=primary_key, base_path=self.base_path)

        if not os.path.exists(rootpath):
            logger.debug(f"Path {rootpath} does not exist. Returning empty list.")
            return []
        
        if not os.path.isdir(rootpath):
            msg = f"Path {rootpath} is not a directory."
            logger.error(msg)
            raise NotADirectoryError(msg)
        
        
        objects = []
        # Get all the non-hidden folders in the path
        subfolders = get_basenames(rootpath)
        for folder in subfolders:
            obj = self.read_object(cls, primary_key={**primary_key, missing_key: folder})
            if obj:
                objects.append(obj)
        logger.debug(f"Found {len(objects)} objects of type {cls.__name__} in {rootpath}")

        if order_by is None:
            return objects
        elif isinstance(order_by, str):
            objects.sort(key=lambda x: getattr(x, order_by))
        elif callable(order_by):
            objects.sort(key=order_by)
        else:
            msg = f"order_by must be a string or a callable, got {type(order_by)}"
            logger.error(msg)
            raise ValueError(msg)
        return objects
        

    def update_object(self, data: BaseModel) -> None:
        """
        Update an existing object in the specified file with the given data.
        
        Args:
            filepath (str): The path to the file containing the object.
            data (BaseModel): The data to update the object with.
        """
        logger.trace(f"Updating {data.__class__.__name__} with data: {data.model_dump()}")
        filepath = obj_to_filepath(data, base_path=self.base_path)  # This will raise an error if the object is not valid
        
        if not os.path.exists(filepath):
            logger.error(f"File {filepath} does not exist. Cannot update.")
            raise FileNotFoundError(f"File {filepath} does not exist.")
        
        if not os.path.isfile(filepath):
            logger.error(f"Path {filepath} is not a file.")
            raise NotADirectoryError(f"Path {filepath} is not a file.")
        
        # ATOMIC WRITE: tmp + fsync + rename — the update lands whole or
        # the old file survives untouched
        from uuid import uuid4 as _uuid4
        tmp = f"{filepath}.{_uuid4().hex[:8]}.tmp"
        with _WRITE_LOCK:
            with open(tmp, 'w') as f:
                _payload = self._rewrite_locators(json.loads(data.model_dump_json()), outbound=True)
                _payload = _write_sidecars(data.__class__.__name__,
                                           os.path.dirname(filepath), _payload,
                                           base_path=str(self.base_path))
                f.write(json.dumps(_payload, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, filepath)

        # sync the parent folder
        parent_path = os.path.dirname(filepath)
        fs_dir = os.open(parent_path, os.O_DIRECTORY)
        os.fsync(fs_dir)
        os.close(fs_dir)

    def delete_object(self, cls: BaseModel, primary_key: dict[str,str],
                      soft: bool = True) -> Optional[BaseModel]:
        """
        Delete an object from a file.   If it existed, then return the object so
        that it could be used for further processing (e.g. logging, undoing, unlinking, etc).

        Args:
            cls (BaseModel): The class of the object to be deleted.
            primary_key: The object's primary key.
            soft: True routes the delete through the wastebasket (recoverable).
                False HARD-removes it — for DERIVED data (layout pages) that must
                never bury a real delete's undo behind trash churn.
        """

        logger.trace(f"Deleting {cls.__name__} with primary key: {primary_key}")
        instance = self.read_object(cls=cls, primary_key=primary_key)
        logger.debug(f"Instance to delete: {instance}")
        if instance is None:
            logger.debug(f"File {cls.__name__} does not exist. Cannot delete.")
            return None

        filepath = obj_to_filepath(instance, base_path=self.base_path)
        if soft:
            logger.debug(f"Soft-deleting {os.path.dirname(filepath)}")
            from storage.trash import soft_delete
            soft_delete(str(self.base_path), os.path.dirname(filepath), note=cls.__name__)
        else:
            # DERIVED DATA: hard-remove so re-flowed layout pages never churn the
            # wastebasket and bury a real delete's undo
            import shutil
            logger.debug(f"Hard-deleting {os.path.dirname(filepath)}")
            shutil.rmtree(os.path.dirname(filepath), ignore_errors=True)

        # sync the grandparent folder
        grandparent_path = os.path.dirname(os.path.dirname(filepath))
        fs_dir = os.open(grandparent_path, os.O_DIRECTORY)
        os.fsync(fs_dir)
        os.close(fs_dir)

        return instance
    
    def _list_images(self, path: str) -> list[str]:
        logger.debug(f"Images path: {path}")
        images = []
        # If the folder does not exist, return an empty list
        if not os.path.exists(path):
            return images
        if not os.path.isdir(path):
            logger.error(f"Path {path} is not a directory.")
            raise NotADirectoryError(f"Path {path} is not a directory.")
        # If the image exists, then return all the image files in the folder.

        # Sync the directory
        dir_fd = os.open(path, os.O_DIRECTORY)
        os.fsync(dir_fd)  # ensure directory entry is committed
        os.close(dir_fd)

        for item in os.listdir(path):
            if item.startswith("."):
                logger.debug(f"Skipping hidden item: {item}")
                continue
            item_path = os.path.join(path, item)
            if not os.path.isfile(item_path):
                logger.debug(f"Skipping non-file item: {item}")
                continue
            ext = os.path.splitext(item)[1].lower()
            # remove leading "." from extension
            ext = ext[1:]
            if ext in IMAGE_FILE_EXTENSIONS:
                images.append(item_path)
            else:
                logger.debug(ext)
                logger.debug(f"Skipping non-image item {item}")
        return images

    def list_images(self, obj: BaseModel) -> list[str]:
        """
        List all images associated with a given object.
        """
        logger.trace(f"Listing images for {obj.__class__.__name__} with primary key: {obj.primary_key}")
        return self._list_images(obj_to_imagepath(obj, base_path=self.base_path))
    
    def find_image(self, obj: BaseModel, locator: str) -> Optional[str]:
        """
        Find an image associated with a given object.  The image_locator must be a file path.

        Args:
            obj (BaseModel): The object to which the image is associated.
            image_locator (str): The file path of the image to find.
        """
        logger.trace(f"Finding image for {obj.__class__.__name__} with primary key: {obj.primary_key} and image locator: {locator}")
        images = self.list_images(obj)
        logger.debug(f"Images found: {images}")
        for image in images:
            if image == locator:
                return image
        return None
    
    def find_reference_image(self, obj: BaseModel, image_locator: str) -> Optional[str]:
        """
        Find a reference image associated with a given object.  The image_locator must be a file path.
        The relation is used to determine the folder in which the image is stored.

        Args:
            obj (BaseModel): The object to which the image is associated.
            image_locator (str): The file path of the image to find.
            relation (Relation): The relation to use to determine the folder in which the image is stored.
        """
        logger.trace(f"Finding reference image for {obj.__class__.__name__} with primary key: {obj.primary_key}, image locator: {image_locator}")
        uploads = self.list_uploads(obj)
        for upload in uploads:
            if upload == image_locator:
                return upload
        return None

    def list_uploads(self, obj: BaseModel) -> list[str]:
        """
        List all uploads associated with a given object.  These are stored in the 
        "uploads/relation" folder of the object.   
        """
        logger.trace(f"Listing uploads for {obj.__class__.__name__} with primary key: {obj.primary_key}")
        return self._list_images(obj_to_reference_path(obj, base_path=self.base_path))

    def _upload_image(self, path: str, name: str, data: BinaryIO, mime_type: str) -> str:
        if not mime_type.startswith("image/"):
            raise ValueError("Uploaded file is not an image")

        if not os.path.exists(path):
            os.makedirs(path)
        # never clobber an existing image: same-named uploads get a unique stem
        name = os.path.basename(name)
        filepath = os.path.join(path, name)
        if os.path.exists(filepath):
            stem, ext = os.path.splitext(name)
            filepath = os.path.join(path, f"{stem}--{uuid4().hex[:6]}{ext}")
        with open(filepath, 'wb') as f:
            f.write(data.read())
            f.flush()
            os.fsync(f.fileno())

        # sync the parent folder
        parent_path = os.path.dirname(filepath)
        fs_dir = os.open(parent_path, os.O_DIRECTORY)
        os.fsync(fs_dir)
        os.close(fs_dir)


        logger.info(f"Uploaded panel reference image to {filepath}")
        return filepath

    def upload_image(self, obj: BaseModel, name: str, data: BinaryIO, mime_type: str) -> str:
        """ Upload an image for a given object.   The image will be stored in uploads folder
        of the object.   On success it will return the file path of the uploaded image.
        """
        return self._upload_image(obj_to_imagepath(obj, base_path=self.base_path), name, data, mime_type)
    
    def upload_reference_image(self, obj: BaseModel, name: str, data: BinaryIO, mime_type: str) -> str:
        """ Upload an image for a given object.   The image will be stored in uploads folder
        of the object.   On success it will return the file path of the uploaded image.
        """
        return self._upload_image(obj_to_reference_path(obj, base_path=self.base_path), name, data, mime_type)


    # -------------------------------------------------------------------------
    # Series CRUD Operations
    # -------------------------------------------------------------------------
    def find_series_image(self, series_id: str) -> Optional[str]:
        issues: list[Issue] = self.read_all_objects(cls=Issue, primary_key={"series_id": series_id})
        # sort the issues by issue number
        issues.sort(key=lambda x: x.issue_number if x.issue_number is not None else float('inf'))
        for issue in issues:
            cover = self.find_issue_image(series_id=series_id, issue_id=issue.issue_id)
            if cover is not None:
                return cover
        # If no cover is found, return None
        return None

    # -------------------------------------------------------------------------
    # Issue CRUD Operations
    # -------------------------------------------------------------------------

    def find_issue_image(self, series_id: str, issue_id: str) -> Optional[str]:
        covers: list[Cover] = self.read_all_objects(Cover, primary_key={"series_id": series_id, "issue_id": issue_id} )
        # Sort the covers in order Front, Back, Inside Front, Inside Back
        COVER_ORDER = ["front", "inside-front", "inside-back", "back"]

        def order_by(cover: Cover) -> str:
           value = cover.location.value
           if value not in COVER_ORDER:
               logger.error(f"Cover {cover.location} not in COVER_ORDER.  This should never happen.")
               return 4
           idx = COVER_ORDER.index(value)
           logger.debug(f"Cover {cover.location} has index {idx} in COVER_ORDER.")
           return idx


        covers.sort(key=order_by)
        logger.debug(f"Sorted covers: {[cover.location for cover in covers]}")
        # Return the first cover that has an image
        for cover in covers:
            if cover.image is not None and cover.image != "":
                return cover.image
        return None


    # -------------------------------------------------------------------------
    # Character CRUD Operations
    # -------------------------------------------------------------------------
    def find_character_image(self, series_id: str, character_id: str) -> Optional[str]:
        """
        Find the image of a character.
        """
        logger.trace("character.image_filepath() called")
        # THE BASE LOOK IS THE IDENTITY: the portrait prefers the base
        # variant before any composed look — a character card must never
        # silently wear a costume.  A base is 'base', a '… base' name, or
        # (failing those) the character's sole look.
        variants = self.read_all_objects(cls=CharacterVariant, primary_key={"series_id": series_id, "character_id": character_id})

        def _is_base(v):
            nm = (v.name or "").strip().lower()
            return (v.variant_id == "base" or nm == "base" or nm.endswith(" base")
                    or len(variants) == 1)

        # a base with an image wins; then any base; then any look with art
        variants.sort(key=lambda v: (not _is_base(v), v.variant_id))
        for variant in variants:
            filepath = self.find_variant_image(series_id=series_id, character_id=character_id, variant_id=variant.variant_id)
            if filepath is not None:
                return filepath
        return None
    

    # -------------------------------------------------------------------------
    # CharacterVariant CRUD Operations
    # -------------------------------------------------------------------------
    def find_variant_image(self, series_id: str, character_id: str, variant_id: str) -> Optional[str]:
        """
        Find the image of a character variant.
        """
        """
        return the filepath to the representative image for the character model
        """
        # We are going to try to find an image using any of the styles
        variant = self.read_object(cls=CharacterVariant, primary_key={"series_id": series_id, "character_id": character_id, "variant_id": variant_id})
        if variant is None:
            logger.debug(f"Variant {variant_id} for character {character_id} in series {series_id} not found.")
            return None
        variant: CharacterVariant = variant
        # We are going to try to find an image using any of the styles
        styles = variant.images.keys()
        sorted_styles = sorted(styles, key=lambda x: x.lower())
        for style in sorted_styles:
            filepath = variant.images.get(style, None)
            if os.path.exists(filepath):
                    return filepath
        logger.debug(f"No image found for character model {variant.character_id}({variant.name}).")
        return None

    # -------------------------------------------------------------------------
    # StyledImage Crud Operations
    # -------------------------------------------------------------------------
    
    def find_styled_image(self, series_id: str, character_id: str, variant_id: str, style_id: str, name: str) -> Optional[StyledVariant]:
        filepath = name

        if not os.path.exists(filepath):
            logger.debug(f"Styled image {name} for character {character_id} in series {series_id} with variant {variant_id} and style {style_id} not found.")
            return None
        
        if not os.path.isfile(filepath):
            logger.error(f"Path {filepath} is not a file.")
            raise NotADirectoryError(f"Path {filepath} is not a file.")
        

        return filepath

    def find_styled_images(self, series_id: str, character_id: str, variant_id: str, style_id: str) -> list[StyledVariant]:
        variant = self.read_object(
            cls=CharacterVariant,
            primary_key={
                "series_id": series_id,
                "character_id": character_id,
                "variant_id": variant_id
            }
        )
        style = self.read_object(
            cls=ComicStyle,
            primary_key={"style_id": style_id}
        )
        if variant is None:
            logger.debug(f"Variant {variant_id} for character {character_id} in series {series_id} not found.")
            return []
        if style is None:
            logger.debug(f"Style {style_id} not found.")
            return []
        return self.list_images(StyledVariant(
            series_id=series_id,
            character_id=character_id,
            variant_id=variant_id,
            style_id=style_id,
            image_id=""
        ))


    # -------------------------------------------------------------------------
    # Scene CRUD Operations
    # -------------------------------------------------------------------------
    def find_scene_image(self, scene_id: str, issue_id: str, series_id: str) -> Optional[str]:
        """
        Find the image of a scene.   This will search all the panels in the scene,
        ordered by their sequence number, and return the first image that exists.
        If no image is found in any of the panels, then return None.

        """
        panels: list[Panel] = self.read_all_objects(cls=Panel, primary_key={"scene_id": scene_id, "issue_id": issue_id, "series_id": series_id})    
        panels.sort(key=lambda x: x.panel_number)
        
        # Find the first panel that has an image
        for panel in panels:
            if panel.image is None:
                continue
            filepath = self.find_image(
                obj=panel,
                locator=panel.image
            )
            if filepath is not None:
                return filepath
        # No image found in any of the panels
        return None
    
    def find_cover_image(self, series_id: str, issue_id: str, cover_id: str) -> Optional[str]:
        """
        Find the image of a cover.   This will search all the covers in the issue,
        and return the first image that exists.
        If no image is found in any of the covers, then return None.
        """
        cover = self.read_object(
            cls=Cover,
            primary_key={
                "series_id": series_id,
                "issue_id": issue_id,
                "cover_id": cover_id
            }
        )
        if cover is None:
            logger.debug(f"Cover for series {series_id}, issue {issue_id}, cover {cover_id} not found.")
            return None
        
        return cover.image



    def upload_binary_image(self, obj: BaseModel, data: bytes) -> str:
        # sniff the actual format — transparent renders come back as PNG and
        # must keep an extension that says so
        ext = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "jpg"
       
        root_path = obj_to_imagepath(obj=obj, base_path=self.base_path)
        if not os.path.exists(root_path):
            os.makedirs(root_path)
        basename = generate_unique_id(path=root_path, create_folder=False) 
        filepath = os.path.join(root_path, basename + f".{ext}")

        with open(filepath, "wb") as f:
            f.write(data)
            logger.debug(f"Image saved to {filepath}")
        return filepath

    def delete_image(self, locator: str) -> None:
        # if the file does not exist, then return gracefully.
        if not os.path.exists(locator):
            return
        if not os.path.isfile(locator):
            raise NotADirectoryError(f"Path {locator} is not a file.")
        from storage.trash import soft_delete
        soft_delete(str(self.base_path), locator, note="image")
        logger.debug(f"Image {locator} moved to trash.")   
        