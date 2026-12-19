// Compare analytic light bins with points sampled close to the lit boundary.
void clusterTests() {
    using Grid=render::ClusterView;
    uint32_t seed=17708;
    const auto sample=[&] {
        seed=seed*1664525u+1013904223u;
        return float(seed>>8)*(1.f/16777216.f);
    };
    Camera3D camera;
    camera.eye={.6f,3.5f,11.8f};
    camera.target={.1f,.7f,1.2f};
    camera.farPlane=20000.f;
    camera.height=11;
    for (int mode=0;mode<4;++mode) {
        camera.ortho=mode==2;
        camera.fov=mode==1?103:43;
        Mat4 vp=camera.matrix(mode==3?.62f:1.78f);
        if (mode==3) vp[1]=-vp[1]; // reflection
        Grid grid(vp);
        std::array<bool,Grid::count> visited{};
        int hits=0;
        for (int i=0;i<134;++i) {
            Vec3 center((sample()-.5f)*22,(sample()-.5f)*14,(sample()-.5f)*25);
            const float radius=i==0?10120.f:.6f+sample()*24;
            const float cosine=i%4?std::cos(glm::radians(i%5?2+sample()*86:.14f)):-2.f;
            const Vec3 axis=glm::normalize(Vec3(sample()-.5f,sample()-.5f,sample()-.5f));
            const Vec3 side=glm::normalize(glm::cross(axis,std::abs(axis.x)<.85f?Vec3(1,0,0):Vec3(0,1,0)));
            const Vec3 up=glm::cross(axis,side);
            visited.fill(false);
            grid.visit(Vec4(center,radius),axis,cosine,[&](int k) {
                if (k<0 || k>=Grid::count || visited[k]) throw std::runtime_error("duplicate or invalid cluster");
                visited[k]=true;
            });
            for (int j=0;j<400;++j) {
                const float d=j%3?radius*(.01f+.9899f*sample()):radius*.99999f;
                const float facing=cosine<0?2*sample()-1:j%2?cosine+.000001f*(1-cosine):glm::mix(cosine,1.f,sample());
                const float a=6.2831853f*sample();
                auto dir=axis*facing+std::sqrt(std::max(0.f,1-facing*facing))*(side*std::cos(a)+up*std::sin(a));
                Vec4 clip=vp*Vec4(center+d*dir,1);
                if (clip.w<=0 || glm::any(glm::greaterThan(glm::abs(Vec3(clip)),Vec3(clip.w)))) continue;
                auto uv=.5f+.5f*Vec2(clip)/clip.w;
                const int x=std::min(Grid::columns-1,int(Grid::columns*uv.x));
                const int y=std::min(Grid::rows-1,int(Grid::rows*uv.y));
                const int z=std::min(Grid::slices-1,int(4*std::log2(1+clip.w)));
                check(visited[(z*Grid::rows+y)*Grid::columns+x],"light omitted a visible point");
                ++hits;
            }
        }
        check(hits>1500,"sampled enough visible clusters");
    }
}
