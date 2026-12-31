"""Generated, non-patient DICOM series and file/geometry checks for the book audit."""

from pathlib import Path
import struct, sys, shutil, hashlib

BASE = Path(__file__).resolve().parents[2]
CACHE = BASE / ".cache/book-audit"


def prepare_files(work):
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

    work.mkdir(parents=True, exist_ok=True)
    f = work / "dicom"
    f.mkdir(exist_ok=False)
    study, series, frame = [generate_uid() for _ in range(3)]
    for k in range(16):
        fname = f / f"ct-{15 - k:02d}.dcm"
        m = FileMetaDataset()
        m.MediaStorageSOPClassUID = CTImageStorage
        m.MediaStorageSOPInstanceUID = generate_uid()
        m.TransferSyntaxUID = ExplicitVRLittleEndian
        x = FileDataset(str(fname), {}, file_meta=m, preamble=b"\0" * 128)
        x.SOPClassUID = m.MediaStorageSOPClassUID
        x.SOPInstanceUID = m.MediaStorageSOPInstanceUID
        x.FrameOfReferenceUID = frame
        x.StudyInstanceUID = study
        x.SeriesInstanceUID = series
        x.Modality = "CT"
        x.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
        x.StudyID = "1"
        x.PatientName = "Synthetic^Training"
        x.PatientID = "SYNTHETIC"
        x.StudyDate = "20240101"
        x.StudyTime = "120000"
        x.SeriesDescription = "Synthetic CT for ordering test"
        x.SeriesNumber = 1
        x.InstanceNumber = k + 1
        x.PixelSpacing = [0.7, 0.8]
        x.SliceThickness = 2.5
        x.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        x.ImagePositionPatient = [0.0, 0.0, k * 2.5]
        x.Rows = x.Columns = 64
        x.SamplesPerPixel = 1
        x.BitsAllocated = x.BitsStored = 16
        x.HighBit = 15
        x.PixelRepresentation = 1
        x.PhotometricInterpretation = "MONOCHROME2"
        x.RescaleSlope = 1
        x.RescaleIntercept = 0
        x.RescaleType = "HU"
        x.PixelData = struct.pack(
            "<4096h", *[k * 50 + (i + j) % 30 for i in range(64) for j in range(64)]
        )
        x.save_as(str(fname), enforce_file_format=True)
    ich = BASE / ".cache/ICH-ADAPT2.nii.gz"
    assert (
        hashlib.sha256(ich.read_bytes()).hexdigest()
        == "40e9f1cb82dd68e8bd19dccf0ad116c8cb2eb67a8cfadf3ad9155642e4851d89"
    )
    shutil.copyfile(ich, work / ich.name)
    shutil.copyfile(CACHE / "fixtures/CT-brain.nrrd", work / "CT-brain.nrrd")


def verify(case, ctx):
    import slicer, numpy as np

    volumes = [
        v
        for v in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
        if v.GetID() not in ctx["before"] and v.GetImageData()
    ]
    details = [
        dict(
            name=n.GetName(),
            shape=n.GetImageData().GetDimensions(),
            spacing=n.GetSpacing(),
        )
        for n in volumes
    ]
    checks = []

    def check(valid, text):
        checks.append(("通过 " if valid else "未通过 ") + text)

    if case == "1.1":
        before, after = ctx["initial"], ctx["final"]
        check(
            before["layout"]
            == after["layout"]
            == slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView,
            "保留四视图",
        )
        check(
            np.isclose(
                (after["offset"] - before["offset"]) / before["slice_spacing"],
                3,
                atol=0.01,
            ),
            "前进三层",
        )
        check(
            np.isclose(before["fov"][0] / after["fov"][0], 1.5, rtol=0.01),
            "放大至原来 1.5 倍",
        )
    if case == "1.2":
        check(len(volumes) == 1, "恰好一个新标量体")
        if volumes:
            check(
                volumes[0].GetImageData().GetDimensions() == (256, 256, 130),
                "MRHead 体素尺寸",
            )
            check(
                "mrhead" in volumes[0].GetName().replace("-", "").casefold(), "节点名称"
            )
    if case == "1.3a":
        check(len(volumes) == 1, "单个合成序列")
        if volumes:
            v = volumes[0]
            a = slicer.util.arrayFromVolume(v)
            check(a.shape == (16, 64, 64), "16 层 64 × 64")
            check(np.allclose(v.GetSpacing(), (0.8, 0.7, 2.5)), "体素间距")
            k, i, j = np.indices((16, 64, 64))
            check(
                np.array_equal(a, k * 50 + (i + j) % 30),
                "与逐体素合成真值相同，文件名逆序，按位置载入",
            )
    if case == "1.3":
        import zipfile

        check(
            len(volumes) == 2
            and {tuple(v["shape"]) for v in details}
            == {(512, 512, 36), (512, 507, 76)},
            "两份影像的数量和尺寸",
        )
        path = ctx["work"] / "review.mrb"
        check(path.is_file() and zipfile.is_zipfile(path), "单文件 MRB")
        if path.is_file() and zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                check(z.testzip() is None, "压缩包完整")
                check(
                    len([f for f in z.namelist() if f.endswith(".mrml")]) == 1,
                    "MRML 主文件",
                )
                check(
                    len([f for f in z.namelist() if f.endswith((".nrrd", ".nii.gz"))])
                    == 2,
                    "两个独立数据文件",
                )
    return {
        "verdict": "pass"
        if checks and all(c.startswith("通过") for c in checks)
        else "partial"
        if volumes
        else "fail",
        "checks": checks,
        "volumes": details,
    }


if __name__ == "__main__":
    prepare_files(CACHE / "work" / sys.argv[1])
