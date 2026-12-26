"""Optional shape evidence for open bars and repeated hollow line markers."""
import numpy as np
from axes import runs


def outline_stems(points,plane,spec,base):
    # A common tip alone is insufficient: require a visible cap and blank interior.
    if len(points)<2 or spec.get("outline") is False:
        return points
    combined = []
    widths = []
    for left,right in zip(points[::2],points[1::2]):
        x,y,a = left
        u,v,b = right
        i,j = round(x),round(u)
        k = round((y+v)*.5)
        if abs(y-v)>2 or j-i<max(3,a+b) or j-i>.23*plane.shape[1]:
            return points
        top = plane[max(0,k-1):k+2,i:j+1]
        mid = int(round((base+k)*.5))
        if (top.max(0)>.17).mean()<.88 or (plane[mid,i+1:j]>.20).mean()>.35:
            return points
        widths.extend([a,b])
        combined.append(((x+u)/2,(y+v)/2,u-x))
    if len(points)%2 or len(combined)<2 and not spec.get("outline"):
        return points
    spec["outline_width"] = float(np.median(widths))
    return combined


def rings(plane,spec):
    """Require a supported perimeter and an open core, not just two vertical runs."""
    if spec.get("marker") in (False,"none") or spec.get("multi"):
        return []
    visible = plane>.25
    split = np.count_nonzero(np.diff(visible,axis=0),axis=0)>=4
    if split.sum()<2:
        return []
    h,w = plane.shape
    angles = np.arange(32)*np.pi/16
    cs,sn = np.cos(angles),np.sin(angles)
    found = []
    for x in np.flatnonzero(split):
        spans = runs(visible[:,x])
        if len(spans)>6:
            continue
        for index,(lo,hi) in enumerate(spans[:-1]):
            for v,z in spans[index+1:]:
                if not 6<=z-lo<=35 or v-hi<2:
                    continue
                thickness = min(hi-lo,z-v)
                y = (lo+z-1)/2
                radius = (z-lo-thickness)/2
                if thickness>radius or x<radius or x+radius>=w-1 or y<radius or y+radius>=h-1:
                    continue
                def occupancy(r):
                    return visible[np.rint(y+sn*r).astype(int),np.rint(x+cs*r).astype(int)].mean()
                support = occupancy(radius)
                if support<.78 or occupancy(radius*.37)>.51:
                    continue
                found.append((float(support),int(x),float(y),float(radius),float(thickness)))
    kept = []
    for quality,x,y,r,thick in sorted(found,reverse=True):
        if all(abs(x-u)>r+s for u,v,s,d in kept):
            kept.append((x,y,r,thick))
    if not kept or len(kept)<2 and spec.get("marker") not in ("o","circle"):
        return []
    typical = np.median([r for _,_,r,_ in kept])
    return sorted(q for q in kept if abs(q[2]-typical)<=.4*typical)


def collapse_rings(path,spec,plane):
    kept = []
    for x,y,r,thick in rings(plane,spec):
        nearby = [p for p in path if abs(p[0]-x)<=r and abs(p[1]-y)<=r+thick]
        if len(nearby)<max(3,r):
            continue
        # Only the measured centre is meaningful inside a hollow marker.
        path = [p for p in path if abs(p[0]-x)>r+thick*.25 or abs(p[1]-y)>r+thick and p[0]!=x]
        path.append((x,y,thick))
        kept.append((x,y,r,thick))
    if kept:
        spec["observed_rings"] = kept
        path.sort()
    return path
