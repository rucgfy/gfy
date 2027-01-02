using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace RedMesa.Editor
{
    public static class OutpostTools
    {
        [MenuItem("Red Mesa/Open Outpost")]
        static void Open()
        {
            if(EditorApplication.isPlayingOrWillChangePlaymode)return;
            if(!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())return;
            EditorSceneManager.OpenScene("Assets/RedMesa/Scenes/Outpost.unity");
            var camera=GameObject.Find("Main Camera");
            if(camera!=null)Selection.activeGameObject=camera;
            if(SceneView.lastActiveSceneView!=null)
                SceneView.lastActiveSceneView.LookAt(Vector3.zero,Quaternion.Euler(36,0,0),23);
        }
    }

    [CustomEditor(typeof(MesaController))]
    public class MesaControllerEditor : UnityEditor.Editor
    {
        public override void OnInspectorGUI()
        {
            EditorGUILayout.HelpBox("展开 Settings 调整数值。先停止播放，再改参数并保存场景。\nMagazine 是弹匣容量，Shot Damage 是单发伤害，Fire Interval 是两枪之间的秒数。",MessageType.Info);
            DrawDefaultInspector();
            EditorGUILayout.HelpBox("勾选 Skip Title 可直接进入第一波。在 Hierarchy 展开 Cover，选中 Crate 01，按 W 拖动掩体。",MessageType.None);
        }
    }
}
