#if UNITY_5_3_OR_NEWER
using System.Collections.Generic;
using UnityEngine;

namespace RedMesa
{
    // The scene contains real transforms, renderers and colliders. Regenerate
    // only the compact visual mesh after a domain reload, even in edit mode.
    [ExecuteAlways, RequireComponent(typeof(MeshFilter),typeof(MeshRenderer))]
    public sealed class MesaProp : MonoBehaviour
    {
        public Model model;
        private bool refresh;
        private void OnEnable() { Rebuild(); }
        private void OnValidate() { refresh=true; }
        private void Update() { if(refresh)Rebuild(); }
        public void Rebuild()
        {
            refresh=false;
            GetComponent<MeshFilter>().sharedMesh=MesaMeshes.For(model);
        }
        public Piece Read()
        {
            Transform t=transform;
            Pose p=new Pose(MesaMeshes.From(t.position),MesaMeshes.From(t.right),MesaMeshes.From(t.up),MesaMeshes.From(t.forward));
            return new Piece(model,p,MesaMeshes.From(t.lossyScale));
        }
    }

    public static class MesaMeshes
    {
        static readonly Dictionary<Model,Mesh> Cache=new Dictionary<Model,Mesh>();
        public static V From(Vector3 p) {return new V(p.x,p.y,p.z);}
        public static Vector3 To(V p) {return new Vector3(p.x,p.y,p.z);}
        public static Quaternion Rotation(Pose pose)
        {return Quaternion.LookRotation(To(pose.f),To(pose.u));}
        public static Mesh For(Model kind)
        {
            Mesh found;
            if(Cache.TryGetValue(kind,out found)&&found!=null)return found;
            var source=Models.Make(kind);
            var points=new Vector3[source.Length];
            var colors=new Color32[source.Length];
            var indices=new int[source.Length];
            for(int i=0;i<source.Length;i++){
                Vertex v=source[i];
                points[i]=To(v.point);colors[i]=new Color32(v.red,v.green,v.blue,255);indices[i]=i;
            }
            var mesh=new Mesh();
            mesh.name="Red Mesa - "+kind;
            mesh.hideFlags=HideFlags.HideAndDontSave;
            if(source.Length>65535)mesh.indexFormat=UnityEngine.Rendering.IndexFormat.UInt32;
            mesh.vertices=points;mesh.colors32=colors;mesh.triangles=indices;
            mesh.RecalculateBounds();
            Cache[kind]=mesh;return mesh;
        }
    }
}
#endif
