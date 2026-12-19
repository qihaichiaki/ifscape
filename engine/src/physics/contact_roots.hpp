#pragma once
#include <glm/glm.hpp>
#include <array>
#include <algorithm>
#include <numeric>

namespace ifscape::contact_roots {
// A feature of two swept segments reaches radius r at a root of a
// polynomial of degree <= 6. Used only when advancing a support plane
// converges slowly, usually on a shallow crossing between long edges.
struct Polynomial {
    std::array<double,7> c{};
    double operator()(double x) const {
        double y=c[6];
        for (int i=5;i>=0;--i) y=y*x+c[i];
        return y;
    }
};
inline Polynomial operator+(Polynomial p,const Polynomial& q) {
    for (int i=0;i<7;++i) p.c[i]+=q.c[i];
    return p;
}
inline Polynomial operator-(Polynomial p,const Polynomial& q) {
    for (int i=0;i<7;++i) p.c[i]-=q.c[i];
    return p;
}
inline Polynomial operator*(const Polynomial& p,const Polynomial& q) {
    Polynomial result;
    for (int i=0;i<7;++i) for (int j=0;i+j<7;++j) result.c[i+j]+=p.c[i]*q.c[j];
    return result;
}
using Path=std::array<Polynomial,3>;
inline Path line(glm::dvec3 start,glm::dvec3 delta={}) {
    Path result;
    for (int i=0;i<3;++i) result[i].c={start[i],delta[i]};
    return result;
}
inline Path operator-(const Path& p,const Path& q) {
    return {p[0]-q[0],p[1]-q[1],p[2]-q[2]};
}
inline Path cross(const Path& a,const Path& b) {
    return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
}
inline Polynomial dot(const Path& a,const Path& b) {
    return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
}

struct Cuts {
    // Include stationary points too: a grazing root need not change sign.
    // The caller tests finite feature membership and actual separation.
    // At most 2 endpoints + 1+2+3+4+5+6 real roots across all derivatives.
    std::array<double,32> value{0,1};
    int size=2;
    void insert(const Polynomial& p,int degree=6) {
        while (degree>0 && !p.c[degree]) --degree;
        if (!degree) return;
        Polynomial slope;
        for (int i=1;i<=degree;++i) slope.c[i-1]=i*p.c[i];
        insert(slope,degree-1);
        const int n=size;
        for (int i=1;i<n;++i) {
            double a=value[i-1],b=value[i];
            const double fa=p(a),fb=p(b);
            if (!fa || !fb || (fa<0)==(fb<0)) continue;
            for (int k=0;k<55;++k) {
                const double x=std::midpoint(a,b);
                if (x==a || x==b) break;
                const double f=p(x);
                if ((f<0)==(fa<0)) a=x; else b=x;
            }
            if (size<int(value.size())) value[size++]=std::midpoint(a,b);
        }
        std::sort(value.begin(),value.begin()+size);
    }
};

template<class F>
void pair(const Path& a,const Path& b,const Path& c,const Path& d,const Polynomial& rr,F&& test) {
    const Path u=b-a,v=d-c;
    const auto edge=[&](const Path& offset,const Path& direction) {
        const auto area=cross(offset,direction);
        test(dot(area,area)-rr*dot(direction,direction));
    };
    for (const Path* x:{&a,&b}) {
        for (const Path* y:{&c,&d}) test(dot(*x-*y,*x-*y)-rr);
        edge(*x-c,v);
    }
    edge(c-a,u); edge(d-a,u);
    const auto normal=cross(u,v);
    const auto height=dot(a-c,normal);
    test(height*height-rr*dot(normal,normal));
}
} // namespace ifscape::contact_roots
