uniform sampler2D depthMap;
// Six levels, 2x2 through 64x64. Round up so an odd final row or column
// participates. Sky and padding have an empty interval [1,-1].
ivec2 gridSize(int level) {
    return (((textureSize(depthMap,0)+63)/64)*64)>>level;
}
int tileAddress(ivec2 cell,int level) {
    ivec2 base=gridSize(0),dim=base>>level;
    int first=(base.x*base.y-4*dim.x*dim.y)/3;
    return first+cell.x+cell.y*dim.x;
}
