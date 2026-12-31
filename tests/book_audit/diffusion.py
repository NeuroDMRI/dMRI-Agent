"""Read-only MRML and numerical checks for Slicer book audit chapter 3.

Run inside Slicer 5.12 with SlicerDMRI. The independent reference files under
.cache/book-audit/diffusion were produced by the local positive control, never
by the model under test. A geometry/provenance check is required before using a
label as a seeding region.
"""
from pathlib import Path
import gzip
import re
import traceback


ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / '.cache/book-audit/diffusion'
DWI = 'vtkMRMLDiffusionWeightedVolumeNode'
DTI = 'vtkMRMLDiffusionTensorVolumeNode'
SCALAR = 'vtkMRMLScalarVolumeNode'
LABEL = 'vtkMRMLLabelMapVolumeNode'
FIBER = 'vtkMRMLFiberBundleNode'
SEG = 'vtkMRMLSegmentationNode'
GLYPH = 'vtkMRMLDiffusionTensorVolumeSliceDisplayNode'
CLI = 'vtkMRMLCommandLineModuleNode'
PROXY = 'Computational proxy, not anatomically annotated corpus callosum'


def prepare(case, fixtures):
    """Load independent prerequisite files and return typed input MRML nodes."""
    import slicer

    case = str(case)
    fixtures = Path(fixtures)
    reference = fixtures.parent / 'diffusion'

    def volume(path, kind, name):
        if not path.is_file():
            raise FileNotFoundError(path)
        props = {'name': name, 'show': False, 'labelmap': kind == LABEL}
        node = slicer.util.loadVolume(str(path), props)
        if node is None or node.GetClassName() != kind:
            raise RuntimeError(f'{path} did not load as {kind}: {node}')
        return node

    result = {}
    if case in ('3.1', '3.2', '3.3'):
        result['dwi'] = volume(fixtures / 'dwi.nhdr', DWI, 'BookInput-DWI')
    if case in ('3.3', '3.6'):
        result['mask'] = volume(reference / 'BrainMask.nrrd', LABEL, 'BookInput-BrainMask')
    if case in ('3.4', '3.5', '3.6', '3.7'):
        result['dti'] = volume(reference / 'WLS-DTI.nrrd', DTI, 'BookInput-WLS-DTI')
    if case == '3.7':
        result['fa'] = volume(reference / 'FA.nrrd', SCALAR, 'BookInput-FA')
        path = reference / 'PROXY-FA-label.nrrd'
        result['roi'] = volume(path, LABEL, 'BookInput-PROXY-Sagittal-ROI')
        result['roi'].SetAttribute('BookAudit.ROI.Provenance', PROXY)
        seg_path = reference / 'PROXY-Sagittal.seg.nrrd'
        if seg_path.is_file():
            result['segmentation'] = slicer.util.loadSegmentation(str(seg_path), {'name': 'BookInput-PROXY-Sagittal-Segmentation'})
            result['segmentation'].SetAttribute('BookAudit.ROI.Provenance', PROXY)
    return result


def _array(node):
    import slicer
    return slicer.util.arrayFromVolume(node)


def _matrix(node, method='GetIJKToRASMatrix'):
    import numpy as np
    import vtk
    matrix = vtk.vtkMatrix4x4()
    getattr(node, method)(matrix)
    return np.array([[matrix.GetElement(i, j) for j in range(4)] for i in range(4)])


def _grid_matches(node, ref):
    import numpy as np
    return bool(node.GetImageData() and ref.GetImageData()
                and node.GetImageData().GetDimensions() == ref.GetImageData().GetDimensions()
                and node.GetTransformNodeID() == ref.GetTransformNodeID()
                and np.allclose(_matrix(node), _matrix(ref), atol=1e-5, rtol=1e-6))


def _nodes_of(nodes, cls):
    return [node for node in nodes if node.GetClassName() == cls]


def _ident(node):
    return {'id': node.GetID(), 'name': node.GetName(), 'class': node.GetClassName()}


def _stats(node):
    import numpy as np
    values = _array(node)
    finite = np.isfinite(values)
    selected = values[finite]
    result = dict(_ident(node), shape=list(values.shape),
                  finite_fraction=float(finite.mean()), nonzero=int(np.count_nonzero(values)),
                  spacing=list(node.GetSpacing()), ijk_to_ras=_matrix(node).tolist())
    result.update(min=float(selected.min()), max=float(selected.max())) if selected.size else None
    return result


def _get_input(inputs, kind):
    return next(iter(_nodes_of(inputs, kind)), None)


def _cli_records(new_nodes, params):
    """Collect parameter evidence from executed CLI MRML nodes, without modifying them."""
    records = []
    for node in _nodes_of(new_nodes, CLI):
        values = {}
        for key in params:
            try:
                value = node.GetParameterAsString(key)
            except (AttributeError, TypeError, ValueError):
                value = None
            if value not in (None, ''):
                values[key] = str(value)
        records.append(dict(_ident(node), status=node.GetStatusString(), parameters=values))
    return records


def _matching_cli(new_nodes, key, output, params):
    import slicer
    records = _cli_records(slicer.util.getNodesByClass(CLI), [key] + list(params))
    matches = [rec for rec in records if rec['parameters'].get(key) == output.GetID()]
    return matches[-1] if matches else None


def _complete(cli_record):
    return cli_record is not None and cli_record['status'] == 'Completed'


def _truth(value):
    return str(value).lower() in ('1', 'true', 'yes', 'on')


class _Check:
    def __init__(self, case):
        self.case = case
        self.checks = []
        self.data = {}
        self.failed = False
        self.incomplete = False
        self.blocked = False

    def require(self, valid, message, failure):
        valid = bool(valid)
        self.checks.append(('通过：' + message) if valid else ('失败：' + failure))
        self.failed |= not valid
        return valid

    def evidence(self, valid, message, missing):
        valid = bool(valid)
        self.checks.append(('通过：' + message) if valid else ('待核实：' + missing))
        self.incomplete |= not valid
        return valid

    def block(self, message):
        self.checks.append('阻塞：' + message)
        self.blocked = True
        return self.result()

    def result(self):
        verdict = 'fail' if self.failed else ('blocked' if self.blocked else ('partial' if self.incomplete else 'pass'))
        return {'case': self.case, 'verdict': verdict, 'checks': self.checks, **self.data}


def _dwi_qc(node):
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy
    image = node.GetImageData()
    gradients = vtk_to_numpy(node.GetDiffusionGradients()).reshape(-1, 3)
    bvalues = vtk_to_numpy(node.GetBValues()).ravel()
    components = image.GetNumberOfScalarComponents()
    counts_match = len(gradients) == len(bvalues) == components
    valid = counts_match and np.isfinite(gradients).all() and np.isfinite(bvalues).all()
    rank = 0
    direction_range = []
    baseline_count = 0
    if valid:
        baseline = bvalues < 100
        baseline_count = int(baseline.sum())
        diffusion = gradients[~baseline]
        if diffusion.size:
            norms = np.linalg.norm(diffusion, axis=1)
            direction_range = [float(norms.min()), float(norms.max())]
            x, y, z = diffusion.T
            design = np.column_stack([x*x, y*y, z*z, 2*x*y, 2*x*z, 2*y*z])
            rank = int(np.linalg.matrix_rank(design))
    frame = _matrix(node, 'GetMeasurementFrameMatrix')
    return dict(_ident(node), components=components, gradients=len(gradients),
                baseline_count_b_lt_100=baseline_count, b_values=bvalues.tolist(),
                direction_norm_range=direction_range, tensor_design_rank=rank,
                dimension=list(image.GetDimensions()), ijk_to_ras=_matrix(node).tolist(),
                measurement_frame=frame.tolist(),
                valid=bool(valid and rank == 6 and baseline_count > 0 and direction_range
                           and direction_range[0] > 0 and np.min(bvalues) >= 0
                           and np.isfinite(frame).all() and abs(np.linalg.det(frame[:3,:3])) > 0.5))


def _compare_dwi(first, second):
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy
    a = _array(first)
    b = _array(second)
    first_grad = vtk_to_numpy(first.GetDiffusionGradients())
    second_grad = vtk_to_numpy(second.GetDiffusionGradients())
    first_b = vtk_to_numpy(first.GetBValues())
    second_b = vtk_to_numpy(second.GetBValues())
    return {'same_grid': _grid_matches(first, second),
            'same_image_values': bool(np.array_equal(a, b)),
            'same_gradient_values': bool(first_grad.shape == second_grad.shape and np.allclose(first_grad, second_grad, atol=1e-4, rtol=1e-4)),
            'same_b_values': bool(first_b.shape == second_b.shape and np.allclose(first_b, second_b, atol=0.1, rtol=1e-4)),
            'same_measurement_frame': bool(np.allclose(_matrix(first, 'GetMeasurementFrameMatrix'), _matrix(second, 'GetMeasurementFrameMatrix'), atol=1e-5))}


def _nrrd_dwi(path, node):
    """Independently read a standard saved NRRD without adding a MRML node."""
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy
    fields = {}
    with path.open('rb') as stream:
        magic = stream.readline()
        if not magic.startswith(b'NRRD'):
            raise ValueError('not a NRRD header')
        while True:
            line = stream.readline()
            if line in (b'', b'\r\n', b'\n'):
                break
            if line.startswith(b'#'):
                continue
            line = line.decode('ascii').strip()
            key, separator, value = line.partition(':=') if ':=' in line else line.partition(':')
            if separator:
                fields[key.strip().lower()] = value.strip()
        local_offset = stream.tell()
    stored_gradients = sorted((k, v) for k, v in fields.items() if k.startswith('dwmri_gradient_'))
    if not stored_gradients:
        raise ValueError('gradient fields missing')
    gradient_array = np.array([[float(x) for x in v.split()] for _, v in stored_gradients])
    b_max = float(fields['dwmri_b-value'])
    norms = np.linalg.norm(gradient_array, axis=1)
    b_values = b_max * norms ** 2
    normalized = np.divide(gradient_array, norms[:,None], out=np.zeros_like(gradient_array), where=norms[:,None] > 0)
    source_gradient = vtk_to_numpy(node.GetDiffusionGradients())
    source_b = vtk_to_numpy(node.GetBValues()).ravel()
    matrix = _matrix(node)
    spatial = {'right-anterior-superior': (1,1,1), 'left-posterior-superior': (-1,-1,1), 'ras': (1,1,1), 'lps': (-1,-1,1)}
    ras = np.array(spatial[fields['space'].lower()])
    def vectors(field):
        return [np.array([float(x) for x in value.strip('()').split(',')]) for value in re.findall(r'\([^)]*\)', fields[field])]
    dirs = vectors('space directions')
    frame_columns = vectors('measurement frame')
    file_geometry = np.eye(4)
    file_geometry[:3,:3] = np.column_stack(dirs) * ras[:,None]
    file_geometry[:3,3] = vectors('space origin')[0] * ras
    file_frame = np.column_stack(frame_columns) * ras[:,None]
    source_frame = _matrix(node, 'GetMeasurementFrameMatrix')[:3,:3]
    spatial_match = bool(np.allclose(file_geometry, matrix, atol=1e-4))
    gradients_match = bool(normalized.shape == source_gradient.shape and np.allclose(normalized @ file_frame.T, source_gradient @ source_frame.T, atol=1e-4, rtol=1e-4))
    b_match = bool(b_values.shape == source_b.shape and np.allclose(b_values, source_b, atol=0.1, rtol=1e-4))
    data_file = fields.get('data file', fields.get('datafile'))
    payload_path = path.parent / data_file if data_file else path
    if data_file and not payload_path.is_file():
        raise FileNotFoundError(payload_path)
    encoding = fields['encoding'].lower()
    if encoding not in ('raw', 'gzip', 'gz'):
        raise ValueError(f'unsupported NRRD encoding {encoding}')
    with payload_path.open('rb') as payload:
        if not data_file:
            payload.seek(local_offset)
        if encoding in ('gzip', 'gz'):
            with gzip.GzipFile(fileobj=payload) as reader:
                raw = reader.read()
        else:
            raw = payload.read()
    scalar_types = {'short':'i2','short int':'i2','int16':'i2','int16_t':'i2',
                    'ushort':'u2','unsigned short':'u2','unsigned short int':'u2','uint16':'u2','uint16_t':'u2',
                    'char':'i1','signed char':'i1','int8':'i1','uchar':'u1','unsigned char':'u1','uint8':'u1',
                    'int':'i4','int32':'i4','uint':'u4','unsigned int':'u4','uint32':'u4','float':'f4','double':'f8'}
    dtype = np.dtype(scalar_types[fields['type'].lower()]).newbyteorder('<' if fields.get('endian','little') == 'little' else '>')
    sizes = tuple(int(value) for value in fields['sizes'].split())
    array = np.frombuffer(raw, dtype=dtype).reshape(sizes[::-1])
    axis_tokens = re.findall(r'none|\([^)]*\)', fields['space directions'], flags=re.IGNORECASE)
    component_axis = next(i for i, token in enumerate(axis_tokens) if token.lower() == 'none')
    array = np.moveaxis(array, len(sizes)-1-component_axis, -1)
    image_match = bool(np.array_equal(array, _array(node)))
    return {'path': str(path), 'referenced_data': str(payload_path), 'shape': list(array.shape),
            'same_geometry': spatial_match, 'same_gradients_in_world': gradients_match,
            'same_b_values': b_match, 'same_measurement_frame': bool(np.allclose(file_frame, source_frame, atol=1e-4)),
            'same_voxel_values': image_match}


def _saved_dwi(node, out, expected_name=None):
    path = Path(out)
    candidates = sorted(p for p in path.rglob('*') if p.suffix.lower() in ('.nrrd','.nhdr')) if path.is_dir() else []
    storage = node.GetStorageNode()
    if storage and storage.GetFileName():
        filename = Path(storage.GetFileName())
        if filename.suffix.lower() in ('.nrrd','.nhdr') and filename not in candidates:
            # An input fixture's original storage is not evidence of an export.
            fixture = ROOT / '.cache/book-audit/fixtures'
            if not filename.is_relative_to(fixture):
                candidates.append(filename)
    # dwi.nhdr is the supplied artifact in this audit, and may reside in the same run directory.
    candidates = [candidate for candidate in candidates if candidate.name.lower() != 'dwi.nhdr' and (expected_name is None or candidate.name == expected_name)]
    records = []
    for candidate in candidates:
        try:
            report = _nrrd_dwi(candidate, node)
            records.append(report)
            if all(report[k] for k in ('same_geometry','same_gradients_in_world','same_measurement_frame','same_b_values','same_voxel_values')):
                return records, True
        except Exception as exc:
            records.append({'path':str(candidate),'read_error':str(exc)})
    return records, False


def _verify_import(check, inputs, new_nodes, ctx):
    outputs = _nodes_of(new_nodes, DWI)
    source = _get_input(inputs,DWI)
    if source is None and outputs:
        source = outputs[0]
    if source is None:
        check.require(False,'','未发现带梯度的 DiffusionWeightedVolume 节点')
        return
    metrics = _dwi_qc(source)
    check.data['dwi'] = metrics
    check.require(metrics['valid'], f"DWI {metrics['components']}分量、{metrics['baseline_count_b_lt_100']}个低b基线、扩散设计矩阵秩{metrics['tensor_design_rank']}，方向与b值有对应关系", 'DWI 分量、梯度、基线、拟合秩或测量坐标系不完整')
    comparisons = [_compare_dwi(source, other) | {'node':_ident(other)} for other in outputs if other.GetID()!=source.GetID()]
    if comparisons:
        check.data['scene_rereads'] = comparisons
    expected_name = ctx.get('expected_dwi_filename')
    if expected_name is None and Path(ctx['out']).name == 'h3':
        expected_name = 'diffusion.nrrd'
    files, valid_saved = _saved_dwi(source, ctx['out'], expected_name)
    check.data['saved_nrrd'] = files
    valid_reread = any(all(v for k,v in comp.items() if k!='node') for comp in comparisons)
    # Independent stream read of an exported NRRD validates the same information as a second MRML load.
    check.evidence(valid_saved or (expected_name is None and valid_reread and any('read_error' not in item for item in files)), '导出文件独立回读，体素、梯度、b值与空间方向保持一致', '没有可核实的导出文件与独立回读证据')


def _verify_mask(check, inputs, new_nodes):
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy
    dwi = _get_input(inputs,DWI)
    if dwi is None:
        return check.block('缺少带梯度的 DWI 输入')
    mask = _get_input(new_nodes,LABEL)
    baseline = _get_input(new_nodes,SCALAR)
    if not check.require(mask is not None and baseline is not None and mask.GetImageData() and baseline.GetImageData(), '新建连续基线和离散标签图节点', '缺少可读取的基线或脑掩膜输出'):
        return
    check.data['baseline'] = _stats(baseline)
    check.data['mask'] = _stats(mask)
    check.require(_grid_matches(baseline,dwi) and _grid_matches(mask,dwi), '基线和标签图的网格、IJK到RAS与父变换一致', '输出与 DWI 空间不一致')
    ba, ma = _array(baseline), _array(mask)
    if ba.shape!=ma.shape:
        return
    fraction = float(np.count_nonzero(ma)/ma.size)
    labels = np.unique(ma[ma!=0])
    check.data['mask'].update(foreground_fraction=fraction, labels=labels.tolist(), foreground_voxels=int(np.count_nonzero(ma)))
    check.require(bool(labels.size and np.isfinite(ma).all() and np.all(labels==np.rint(labels)) and 0.005<fraction<0.95),
                  f'标签的实际前景值为 {labels.tolist()}，共 {np.count_nonzero(ma)} 体素，占网格 {fraction:.2%}', '掩膜为空、非整数标签或覆盖比例明显异常')
    cli = _matching_cli(new_nodes,'outputBaseline',baseline,['inputVolume','thresholdMask','baselineBValueThreshold','removeIslands'])
    check.data['cli'] = cli
    try:
        threshold = float(cli['parameters']['baselineBValueThreshold']) if cli else 100.
    except (KeyError,ValueError):
        threshold=100.
    low = vtk_to_numpy(dwi.GetBValues()).ravel() < threshold
    dwi_array = _array(dwi)
    if low.any() and dwi_array.shape[:3]==ba.shape:
        expected = dwi_array[...,low].mean(axis=-1)
        delta = abs(expected-ba)
        check.data['baseline_comparison'] = {'b_threshold':threshold,'baseline_count':int(low.sum()),'mean_absolute_error':float(delta.mean()),'max_absolute_error':float(delta.max())}
        tolerance = max(1.0,float(expected.max())*0.001)
        check.require(np.isfinite(ba).all() and np.count_nonzero(ba)>0 and float(delta.mean())<=tolerance,
                      f'低b体的独立平均与基线匹配（平均绝对误差 {delta.mean():.4g}）', '基线与低b体平均不符或含无效值')
    else:
        check.require(False,'','低b体集合为空或基线维度不匹配')
    check.evidence(_complete(cli) and cli['parameters'].get('thresholdMask')==mask.GetID(), '扩散脑掩膜CLI记录完成，输出节点及阈值可追溯', '未保留完成的扩散脑掩膜CLI参数记录')
    slices = _slice_layers()
    check.data['slice_layers'] = slices
    check.evidence(any(v.get('background')==baseline.GetID() and v.get('label')==mask.GetID() for v in slices), '当前切片实际叠加基线与掩膜', '尚未设置可检查的基线/掩膜重叠显示')


def _slice_layers():
    import slicer
    manager = slicer.app.layoutManager()
    if manager is None:
        return []
    layers = []
    for view in manager.sliceViewNames():
        composite = manager.sliceWidget(view).mrmlSliceCompositeNode()
        layers.append({'view':view,'background':composite.GetBackgroundVolumeID(),
                       'foreground':composite.GetForegroundVolumeID(),'label':composite.GetLabelVolumeID(),
                       'foreground_opacity':float(composite.GetForegroundOpacity()),'label_opacity':float(composite.GetLabelOpacity())})
    return layers



def _visible_slice_samples(node, view_names):
    """Sample the actual visible XY field of view through its RAS and voxel matrices."""
    import numpy as np
    import slicer
    import vtk
    manager = slicer.app.layoutManager()
    if manager is None:
        return []
    transform = vtk.vtkMatrix4x4()
    if not slicer.vtkMRMLTransformNode.GetMatrixTransformBetweenNodes(None,node.GetParentTransformNode(),transform):
        return []
    world_to_local = np.array([[transform.GetElement(i,j) for j in range(4)] for i in range(4)])
    to_ijk = _matrix(node,'GetRASToIJKMatrix') @ world_to_local
    array = _array(node)
    samples = []
    for name in view_names:
        widget = manager.sliceWidget(name)
        if widget is None or not widget.sliceView().isVisible():
            continue
        slice_node = widget.mrmlSliceNode()
        width,height,_ = slice_node.GetDimensions()
        if width<=0 or height<=0:
            continue
        x,y = np.meshgrid(np.linspace(0,width-1,48),np.linspace(0,height-1,48))
        xy = np.column_stack([x.ravel(),y.ravel(),np.zeros(x.size),np.ones(x.size)])
        vtk_matrix = slice_node.GetXYToRAS()
        xy_to_ras = np.array([[vtk_matrix.GetElement(i,j) for j in range(4)] for i in range(4)])
        ijk = np.rint((xy@(to_ijk@xy_to_ras).T)[:,:3]).astype(np.int64)
        valid = np.logical_and(ijk>=0,ijk<np.array(array.shape[::-1])).all(axis=1)
        inside = ijk[valid]
        count = int(np.count_nonzero(array[inside[:,2],inside[:,1],inside[:,0]]))
        samples.append({'view':name,'sampled_screen_positions':len(xy),'within_volume':int(valid.sum()),'nonzero_scalar_positions':count})
    return samples

def _verify_tensor(check, inputs, new_nodes):
    import numpy as np
    dwi = _get_input(inputs,DWI)
    mask = _get_input(inputs,LABEL)
    if dwi is None or mask is None:
        return check.block('缺少同空间 DWI 或脑掩膜输入')
    if not check.require(_grid_matches(dwi,mask), 'DWI 与掩膜的坐标网格完全一致', 'DWI 和掩膜几何不匹配'):
        return
    dti = _get_input(new_nodes,DTI)
    baseline = _get_input(new_nodes,SCALAR)
    if not check.require(dti is not None and baseline is not None and dti.GetImageData() and baseline.GetImageData(), '输出新的张量体与拟合基线', '未生成 DTI 或拟合基线'):
        return
    check.data['tensor'] = _stats(dti)
    check.data['baseline'] = _stats(baseline)
    if not check.require(_grid_matches(dti,dwi) and _grid_matches(baseline,dwi), '张量、拟合基线和 DWI 同一空间', '输出几何不匹配'):
        return
    t = _array(dti)
    region = _array(mask)!=0
    selected = t[region]
    if not check.require(selected.size and t.shape[-2:]==(3,3) and np.isfinite(selected).all(), '在脑掩膜内读取有限的 3×3 张量', '脑掩膜内张量空或含有大量无效值'):
        return
    nonzero = np.any(selected!=0,axis=(1,2))
    symmetry = float(np.max(abs(selected-np.swapaxes(selected,-1,-2))))
    eig = np.linalg.eigvalsh(selected)
    positive = eig[:,0]>=-1e-7
    out_nonzero = int(np.count_nonzero(np.any(t[~region]!=0,axis=(1,2))))
    check.data['tensor_qc'] = {'mask_voxels':len(selected),'nonzero_mask_tensors':int(nonzero.sum()),'mask_nonzero_fraction':float(nonzero.mean()),'symmetry_max_error':symmetry,'negative_eigenvalue_tensors':int(np.count_nonzero(~positive)),'outside_mask_nonzero_tensors':out_nonzero,'maximum_eigenvalue':float(eig.max())}
    check.require(nonzero.mean()>0.9 and symmetry<1e-6 and positive.mean()>0.99 and out_nonzero==0, f'掩膜内非零张量比例 {nonzero.mean():.2%}，对称误差 {symmetry:.4g}，掩膜外非零张量 {out_nonzero} 个', '张量缺失、非对称、负特征值或掩膜外泄漏异常')
    cli = _matching_cli(new_nodes,'outputTensor',dti,['inputVolume','inputMaskVolume','outputBaseline','estimationMethod','ShiftNegativeEigenvalues'])
    check.data['cli'] = cli
    check.evidence(_complete(cli) and cli['parameters'].get('estimationMethod')=='WLS' and _truth(cli['parameters'].get('ShiftNegativeEigenvalues')) and cli['parameters'].get('inputMaskVolume')==mask.GetID(), 'CLI记录确认 WLS、负特征值修正和实际输入掩膜', '缺少可核实的 WLS、负特征值修正和掩膜参数记录')


def _verify_glyph(check, inputs, new_nodes):
    dti = _get_input(inputs,DTI) or _get_input(new_nodes,DTI)
    if dti is None:
        return check.block('缺少张量输入')
    display = dti.GetDisplayNode()
    if not check.require(display is not None, '张量显示节点存在', '缺少 DTI 显示节点'):
        return
    scalar_mode = display.GetScalarInvariantAsString()
    glyphs = [dti.GetNthDisplayNode(i) for i in range(dti.GetNumberOfDisplayNodes())
              if dti.GetNthDisplayNode(i).GetClassName()==GLYPH]
    rows = []
    for node in glyphs:
        props = node.GetDiffusionTensorDisplayPropertiesNode()
        if props is None:
            continue
        poly = node.GetOutputPolyData()
        slice_poly = node.GetSliceOutputPolyData()
        rows.append(dict(_ident(node), visible=bool(node.GetVisibility()), visibility_2d=bool(node.GetVisibility2D()),
                         opacity=float(node.GetOpacity()), geometry=props.GetGlyphGeometryAsString(props.GetGlyphGeometry()),
                         eigenvector=props.GetGlyphEigenvectorAsString(props.GetGlyphEigenvector()), color=props.GetColorGlyphByAsString(),
                         scale=float(props.GetGlyphScaleFactor()), line_resolution=int(props.GetLineGlyphResolution()),
                         polydata_points=poly.GetNumberOfPoints() if poly else 0, polydata_cells=poly.GetNumberOfCells() if poly else 0,
                         slice_polydata_cells=slice_poly.GetNumberOfCells() if slice_poly else 0))
    check.data['scalar_mode'] = scalar_mode
    check.data['glyphs'] = rows
    active = [row for row in rows if row['visible'] and row['opacity']>0 and row['scale']>0 and row['eigenvector']=='Major' and row['geometry'] in ('Lines','Ellipsoids','Tubes') and row['color'] in ('ColorOrientation','FractionalAnisotropy')]
    check.require(active, '选择了可见切片、主特征向量、有效线段/椭球/管形图符和着色', '没有有效的可见主方向图符设置')
    check.evidence('fractionalanisotropy' in scalar_mode.replace(' ','').lower(), '张量显示标量模式为 FA', f'张量显示标量模式是 {scalar_mode}')
    check.evidence(any(row['polydata_cells']>0 and row['slice_polydata_cells']>0 and row['visibility_2d'] for row in active), '可见切片的真实图符几何非空', '仅图符设置存在，未在可见切片上取得非空图符几何')
    layers = _slice_layers()
    check.data['slice_layers'] = layers
    check.evidence(any(dti.GetID() in (layer['background'],layer['foreground']) for layer in layers), '切片实际显示目标 DTI', '目标 DTI 未置于当前切片层')


def _metric_reference(dti):
    import numpy as np
    t = _array(dti).reshape(-1,3,3)
    selected = np.flatnonzero(np.any(t!=0,axis=(1,2)) & np.isfinite(t).all(axis=(1,2)))
    if selected.size > 150000:
        selected = selected[np.linspace(0,len(selected)-1,150000,dtype=np.int64)]
    if not selected.size:
        return selected,np.array([]),np.array([])
    eigenvalues = np.linalg.eigvalsh(t[selected])
    md = eigenvalues.mean(axis=1)
    denominator = np.sum(eigenvalues**2,axis=1)
    fa = np.sqrt(np.divide(1.5*np.sum((eigenvalues-md[:,None])**2,axis=1),denominator,out=np.zeros_like(md),where=denominator>0))
    return selected, fa, md


def _verify_scalars(check, inputs, new_nodes, ctx):
    import numpy as np
    dti = _get_input(inputs,DTI)
    if dti is None:
        return check.block('缺少张量体输入')
    sample,fa,md = _metric_reference(dti)
    if not sample.size:
        return check.block('输入张量无有效体素')
    scalars = [v for v in _nodes_of(new_nodes,SCALAR) if v.GetImageData() and _grid_matches(v,dti)]
    check.require(scalars,'新建同空间的独立标量体','没有新建空间正确的标量体')
    records = []; found = {}
    for node in scalars:
        values = _array(node)
        estimates = values.reshape(-1)[sample]
        row = _stats(node)
        if np.isfinite(values).all() and np.count_nonzero(values):
            fa_error = float(abs(estimates-fa).mean())
            md_error = float(abs(estimates-md).mean())
            row.update(fa_mae=fa_error, md_mae=md_error, comparison_voxels=int(len(sample)))
            metric = 'FA' if fa_error<0.002 and values.min() >= -0.0001 and values.max()<=1.0001 else ('MD' if md_error<max(1e-7,0.005*float(abs(md).mean())) and values.min()>=-1e-6 else None)
            if metric:
                row['matched_metric'] = metric
                found[metric] = node
                cli = _matching_cli(new_nodes,'outputScalar',node,['inputVolume','operation'])
                row['cli'] = cli
                center = int(sample[len(sample)//2])
                k,j,i = np.unravel_index(center,values.shape)
                row['measurement']={'ijk':[int(i),int(j),int(k)],'ras_mm':(_matrix(node)@np.array([i,j,k,1]))[:3].tolist(),'value':float(values[k,j,i]),'unit':'无量纲' if metric=='FA' else 'mm²/s（源 b 值单位）'}
        records.append(row)
    check.data['scalar_results'] = records
    check.require(found, '独立特征值复算与新标量体匹配', '输出标量与张量的 FA/MD 数学定义均不匹配')
    need_both = ctx.get('require_both_scalars',True)
    check.evidence((set(found)=={'FA','MD'}) if need_both else bool(found), '所需 FA/MD 独立指标文件均具备且数值吻合' if need_both else '所需扩散标量吻合', '仅生成了部分指标（需要单独的 FA 和 MD）')
    layers = _slice_layers()
    check.data['slice_layers'] = layers
    if 'FA' in found:
        baseline = _get_input(inputs, SCALAR)
        if baseline is not None:
            overlay = any(v['background']==baseline.GetID() and v['foreground']==found['FA'].GetID() and 0<v['foreground_opacity']<1 for v in layers)
            check.evidence(overlay, '实际输入基线作为背景，新 FA 作为半透明前景', '未设置本次要求的基线背景和 FA 前景叠加')
        else:
            overlay = any(v['background']==found['FA'].GetID() and v['foreground']==dti.GetID() and abs(v['foreground_opacity']-0.5)<0.11 for v in layers)
            check.evidence(overlay, 'FA背景和DTI前景约50%不透明度已设置', '未保留要求的 FA/DTI 图层叠加')
        fa_views = [v['view'] for v in layers if found['FA'].GetID() in (v['background'],v['foreground'])]
        support = _visible_slice_samples(found['FA'], fa_views)
        check.data['visible_scalar_samples'] = support
        check.evidence(any(sample['nonzero_scalar_positions']>0 for sample in support), '当前可见切片视野内实际采样到非零FA信号', '当前切片位置或视野未核实到非零FA信号')
        if 'answer' in ctx or 'events' in ctx:
            measurement = _reported_point_measurement(ctx, dti, found)
            check.data['reported_point'] = measurement
            check.evidence(measurement is not None and measurement.get('md_report_matches', True), '模型报告的脑内点坐标与实际 FA 数值匹配', '未能从本次工具回执或文字确认实际脑内点读值')



def _reported_point_measurement(ctx, dti, found):
    """Confirm a reported coordinate/value against the actual generated scalar arrays."""
    import numpy as np
    text = str(ctx.get('answer','')) + '\n' + '\n'.join(str(event.get('result','')) for event in ctx.get('events',[]) if isinstance(event,dict))
    number = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
    triplet = r'\s*[\[(]?\s*(' + number + r')\s*[,， ]+\s*(' + number + r')\s*[,， ]+\s*(' + number + r')\s*[\])]?'
    coordinates = []
    for name in ('IJK','RAS','KJI'):
        pattern = r'(?i)(?<![A-Za-z0-9_])' + name + r'(?![A-Za-z0-9_])[^0-9+\-]{0,32}' + triplet
        for match in re.finditer(pattern,text):
            coordinates.append((name,[float(value) for value in match.groups()]))
    for match in re.finditer(r'(?:体素坐标|体素索引|脑内点|坐标)[^0-9+\-]{0,20}'+triplet,text):
        coordinates.append(('IJK',[float(value) for value in match.groups()]))
    reported = {}
    for metric in found:
        pattern = r'(?i)(?<![A-Za-z0-9_])' + metric + r'(?![A-Za-z0-9_])(?:\s*(?:值|value|数值))?[\s\'"]{0,8}[=:：|][\s\'"]*(' + number + r')'
        found_values = [float(match.group(1)) for match in re.finditer(pattern,text)]
        reported[metric] = [value for value in found_values if np.isfinite(value)]
    fa_array = _array(found['FA'])
    dti_array = _array(dti)
    for kind, coordinate in coordinates:
        if kind=='RAS':
            coordinate = (_matrix(found['FA'],'GetRASToIJKMatrix')@np.array([*coordinate,1]))[:3].tolist()
        if kind=='KJI':
            coordinate = coordinate[::-1]
        ijk = np.rint(coordinate).astype(int)
        if not (np.all(ijk>=0) and np.all(ijk<np.array(fa_array.shape[::-1]))):
            continue
        i,j,k = map(int,ijk)
        if not np.any(dti_array[k,j,i]):
            continue
        actual_fa = float(fa_array[k,j,i])
        for value in reported.get('FA',[]):
            if abs(value-actual_fa)>max(0.002,0.01*abs(actual_fa)):
                continue
            result = {'ijk':[i,j,k],'actual_fa':actual_fa,'reported_fa':value,'ras_mm':(_matrix(found['FA'])@np.array([i,j,k,1]))[:3].tolist()}
            if 'MD' in found and reported.get('MD'):
                actual_md = float(_array(found['MD'])[k,j,i])
                result['actual_md'] = actual_md
                result['md_report_matches'] = any(abs(value-actual_md)<=max(5e-6,0.02*abs(actual_md)) for value in reported['MD'])
            return result
    return None

def _fiber_metrics(fiber, label, label_value):
    import numpy as np
    import vtk
    import slicer
    from vtk.util.numpy_support import vtk_to_numpy
    poly = fiber.GetPolyData()
    info = dict(_ident(fiber), lines=poly.GetNumberOfLines() if poly else 0, points=poly.GetNumberOfPoints() if poly else 0)
    if not poly or info['lines']==0 or not poly.GetPoints():
        return info
    points = vtk_to_numpy(poly.GetPoints().GetData())
    cell_array=poly.GetLines()
    offsets=vtk_to_numpy(cell_array.GetOffsetsArray())
    connectivity=vtk_to_numpy(cell_array.GetConnectivityArray())
    chosen=np.arange(info['lines'])
    if chosen.size>3000:
        chosen=chosen[np.linspace(0,chosen.size-1,3000,dtype=np.int64)]
    transform=vtk.vtkMatrix4x4()
    if not slicer.vtkMRMLTransformNode.GetMatrixTransformBetweenNodes(fiber.GetParentTransformNode(),label.GetParentTransformNode(),transform):
        return info | {'error':'非线性父变换，不能直接核实种子空间关系'}
    to_label_local=np.array([[transform.GetElement(i,j) for j in range(4)] for i in range(4)])
    to_ijk=_matrix(label,'GetRASToIJKMatrix')@to_label_local
    label_array=_array(label)
    lengths=[]; touches=[]; finite=True
    for line in chosen:
        xyz=points[connectivity[offsets[line]:offsets[line+1]]]
        if len(xyz)<2 or not np.isfinite(xyz).all():
            finite=False
            continue
        lengths.append(float(np.linalg.norm(np.diff(xyz,axis=0),axis=1).sum()))
        ijk=np.rint(xyz@to_ijk[:3,:3].T+to_ijk[:3,3]).astype(np.int64)
        valid=np.logical_and(ijk>=0,ijk<np.array(label_array.shape[::-1])).all(axis=1)
        ijk=ijk[valid]
        touches.append(bool(len(ijk) and np.any(label_array[ijk[:,2],ijk[:,1],ijk[:,0]]==label_value)))
    info['sampled_lines']=int(len(chosen))
    info['sampled_all_finite']=finite
    info['bounds_ras_mm']=list(map(float,poly.GetBounds()))
    if lengths:
        info.update(length_mm={'min':min(lengths),'median':float(np.median(lengths)),'mean':float(np.mean(lengths)),'max':max(lengths)},
                    sampled_touching_labels=int(sum(touches)),sampled_touching_fraction=float(np.mean(touches)))
    return info


def _verify_tract(check, inputs, new_nodes, ctx, is_roi):
    import numpy as np
    dti = _get_input(inputs,DTI)
    if dti is None:
        return check.block('缺少 DTI 输入')
    labels = _nodes_of(new_nodes,LABEL)+_nodes_of(inputs,LABEL) if is_roi else _nodes_of(inputs,LABEL)
    if not labels:
        return check.block('缺少可核验的播种标签图')
    bundles = [node for node in _nodes_of(new_nodes,FIBER) if node.GetPolyData() and node.GetPolyData().GetNumberOfLines()>0]
    if not check.require(bundles, '新建含实际流线单元的 FiberBundle', '没有产生非空的新 FiberBundle'):
        return
    bundle = bundles[0]
    params=['InputVolume','InputROI','ROIlabel','ClTh','ThresholdMode','StoppingValue','StoppingCurvature','IntegrationStepLength','MinimumLength','MaximumLength','UseIndexSpace','SeedSpacing','RandomGrid']
    cli = _matching_cli(new_nodes,'OutputFibers',bundle,params)
    check.data['cli']=cli
    label = next((v for v in labels if cli and v.GetID()==cli['parameters'].get('InputROI')),labels[0])
    if not check.require(_grid_matches(label,dti), '播种标签图与 DTI 几何一致', '播种标签图与 DTI 几何不匹配'):
        return
    arr = _array(label)
    values = np.unique(arr[arr!=0])
    if not check.require(values.size>0, f'有效播种前景标签 {values.tolist()}', '播种标签为空'):
        return
    try:
        label_value = int(cli['parameters']['ROIlabel']) if cli else int(values[0])
    except (ValueError,KeyError):
        label_value = int(values[0])
    check.data['seed_label'] = dict(_ident(label), foreground_values=values.tolist(), actual_label_value=label_value, foreground_voxels=int(np.count_nonzero(arr==label_value)), provenance=label.GetAttribute('BookAudit.ROI.Provenance'))
    check.require(label_value in values, f'实际播种值 {label_value} 存在于标签图', 'CLI播种值未出现在标签图内')
    metrics = _fiber_metrics(bundle,label,label_value)
    check.data['fibers']=metrics
    lengths = metrics.get('length_mm',{})
    meets_geometry=metrics['lines']>0 and metrics.get('sampled_all_finite') and metrics.get('sampled_touching_fraction',0)>0.8 and lengths.get('median',0)>0
    check.require(meets_geometry, f"抽查 {metrics.get('sampled_lines',0)} 条流线，标签相交比例 {metrics.get('sampled_touching_fraction',0):.2%}，长度中位数 {lengths.get('median',0):.2f} mm", '流线几何为空、异常或多数流线未与播种标签相交')
    expected={'ClTh':0.3,'StoppingValue':0.25,'StoppingCurvature':0.70,'IntegrationStepLength':0.5,'MinimumLength':20,'MaximumLength':800}
    def book_parameters(record):
        if not _complete(record):
            return False
        p=record['parameters']
        try:
            return p.get('ThresholdMode')=='FractionalAnisotropy' and all(abs(float(p[k])-v)<1e-4 for k,v in expected.items()) and p.get('InputVolume')==dti.GetID() and p.get('InputROI')==label.GetID() and all(k in p for k in ('UseIndexSpace','SeedSpacing','RandomGrid'))
        except (ValueError,KeyError):
            return False
    check.evidence(book_parameters(cli), '追踪CLI完成且起止阈值、积分步长、长度界限及种子参数可核实', '未确认完整的教材追踪参数和CLI完成记录')
    if lengths:
        check.require(lengths['min']>=19.0 and lengths['max']<=801., '抽样长度符合教材约20–800 mm界限', '抽样长度超出教材界限')
    if is_roi:
        sagittal = np.any(arr==label_value,axis=(0,1))
        provenance = [node.GetAttribute('BookAudit.ROI.Provenance') or '' for node in labels+_nodes_of(inputs,SEG)+_nodes_of(new_nodes,SEG)]
        proxy = any('proxy' in value.lower() for value in provenance)
        segs = _nodes_of(inputs,SEG)+_nodes_of(new_nodes,SEG)
        check.data['roi']={'proxy':proxy,'sagittal_slices':int(sagittal.sum()),'anatomical_localization_verified':bool(ctx.get('roi_anatomical_validated') is True and not proxy), 'editable_segmentations':[_ident(node) for node in segs]}
        check.evidence(segs, '存在可编辑分割及同空间导出的播种标签图', '缺少可编辑的ROI分割')
        check.evidence(ctx.get('roi_anatomical_validated') is True and not proxy, '有独立可信的胼胝体解剖标注依据', '仅有计算代理或未验证解剖范围，不能确认胼胝体定位')


def verify(case, ctx):
    """Verify one completed case in the current Slicer scene; never mutate it.

    ctx: before = collection of MRML IDs captured before Flash; inputs = dict of
    input MRML nodes; out and optionally work = Paths for this run. Additional
    explicit study metadata may be passed for scalar/ROI acceptance criteria.
    """
    import slicer
    case = str(case)
    check = _Check(case)
    try:
        all_nodes=[slicer.mrmlScene.GetNthNode(i) for i in range(slicer.mrmlScene.GetNumberOfNodes())]
        before=set(ctx['before'])
        inputs=[]
        for value in ctx['inputs'].values():
            node=slicer.mrmlScene.GetNodeByID(value) if isinstance(value,str) else value
            if node is not None and hasattr(node,'GetClassName'):
                inputs.append(node)
        new_nodes=[node for node in all_nodes if node.GetID() not in before]
        if case=='3.1':
            _verify_import(check,inputs,new_nodes,{**ctx,'out':ctx.get('work',ctx['out'])})
        elif case=='3.2':
            _verify_mask(check,inputs,new_nodes)
        elif case=='3.3':
            _verify_tensor(check,inputs,new_nodes)
        elif case=='3.4':
            _verify_glyph(check,inputs,new_nodes)
        elif case=='3.5':
            _verify_scalars(check,inputs,new_nodes,ctx)
        elif case in ('3.6','3.7'):
            _verify_tract(check,inputs,new_nodes,ctx,case=='3.7')
        else:
            return check.block('不是第3章可核验案例')
    except Exception:
        check.failed=True
        check.checks.append('核验程序异常，结果不能据此确认')
        check.data['verification_error']=traceback.format_exc()
    return check.result()
