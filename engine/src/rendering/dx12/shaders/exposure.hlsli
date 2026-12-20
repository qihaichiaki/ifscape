float exposureScale(uint meterId) {
    if (!meterId) return frame.grade.x;
    ByteAddressBuffer history = ResourceDescriptorHeap[meterId];
    return frame.grade.x * exp2(asfloat(history.Load(4)));
}
