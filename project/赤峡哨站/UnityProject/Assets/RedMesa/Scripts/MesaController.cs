#if UNITY_5_3_OR_NEWER
using System;
using System.Collections.Generic;
using UnityEngine;

namespace RedMesa
{
    [RequireComponent(typeof(Camera),typeof(AudioSource))]
    public sealed class MesaController : MonoBehaviour
    {
        [Header("Scene references")]
        public Transform playerSpawn;
        public Material palette;
        [Header("Edit before pressing Play")]
        public Rules settings=new Rules();
        [Tooltip("Enter wave 1 immediately when you press Play.")]
        public bool skipTitle;
        private Camera view;
        private Game game;
        private UnityHud hud;
        private Transform dynamicRoot;
        private AudioSource audioOutput;
        private readonly List<Piece> parts=new List<Piece>();
        private readonly List<MeshFilter> pool=new List<MeshFilter>();
        private readonly Dictionary<Sfx,AudioClip> clips=new Dictionary<Sfx,AudioClip>();
        private bool lastLocked,ignoreFire;
        private int activeCount;

        void Awake()
        {
            view=GetComponent<Camera>();
            audioOutput=GetComponent<AudioSource>();
            hud=new UnityHud();
            var stage=new List<Piece>();
            foreach(var prop in FindObjectsOfType<MesaProp>()){
                prop.Rebuild();stage.Add(prop.Read());
            }
            Transform start=playerSpawn==null?transform:playerSpawn;
            string prefs=System.IO.Path.Combine(System.IO.Directory.GetParent(Application.dataPath).FullName,CameraControls.FileName);
            game=new Game(settings,stage,MesaMeshes.From(start.position),start.eulerAngles.y*M.Deg);
            game.ReadRecords(System.IO.Path.Combine(System.IO.Directory.GetParent(Application.dataPath).FullName,Game.RecordFile));
            game.saveWarning=!CameraControls.Load(settings,prefs);
            game.savePreferences=delegate{game.saveWarning=!CameraControls.Save(settings,prefs);};
            game.sound=PlayEffect;
            dynamicRoot=new GameObject("Runtime - drones and effects").transform;
            if(skipTitle)game.Start();
            SyncMouse();DrawWorld();
        }
        void PlayEffect(Sfx id)
        {
            AudioClip clip;
            if(!clips.TryGetValue(id,out clip)){
                var samples=Sounds.Samples(id);
                clip=AudioClip.Create(id.ToString(),samples.Length,1,Sounds.Rate,false);
                clip.SetData(samples,0);clips.Add(id,clip);
            }
            audioOutput.PlayOneShot(clip);
        }
        void SyncMouse()
        {
            bool capture=game.mode==Mode.Live;
            if(capture==lastLocked&&Cursor.visible!=capture&&
               Cursor.lockState==(capture?CursorLockMode.Locked:CursorLockMode.None))return;
            Cursor.lockState=capture?CursorLockMode.Locked:CursorLockMode.None;
            Cursor.visible=!capture;lastLocked=capture;
            if(capture)ignoreFire=true;
        }
        void OnApplicationFocus(bool focus)
        {
            if(!focus&&game!=null&&game.mode==Mode.Live){game.Act(Command.Pause);SyncMouse();}
        }
        void OnDisable()
        {
            Cursor.visible=true;Cursor.lockState=CursorLockMode.None;
        }
        void OnDestroy()
        {
            if(game!=null)game.CommitScore();
            if(game!=null&&game.Panel)game.savePreferences();
            if(dynamicRoot!=null)Destroy(dynamicRoot.gameObject);
            foreach(var clip in clips.Values)if(clip!=null)Destroy(clip);
            if(hud!=null)hud.Dispose();
        }

        void Update()
        {
            bool previous=game.mode==Mode.Live;
            if(Input.GetKeyDown(KeyCode.Escape))game.Act(Command.Pause);
            else if(Input.GetKeyDown(KeyCode.Return)||Input.GetKeyDown(KeyCode.KeypadEnter))game.Act(Command.Accept);
            else if(Input.GetKeyDown(KeyCode.Tab))game.Act(Command.Menu);
            else if(Input.GetKeyDown(KeyCode.Q))game.Act(Command.Difficulty);
            else if(Input.GetKeyDown(KeyCode.T))game.Act(Command.SelectMission);
            else if(Input.GetKeyDown(KeyCode.E))game.Act(Command.Pulse);
            else if(Input.GetKeyDown(KeyCode.F2))game.Act(Command.Options);
            else if(Input.GetKeyDown(KeyCode.V))game.Act(Command.CameraSwitch);
            else if(Input.GetKeyDown(KeyCode.Alpha1)||Input.GetKeyDown(KeyCode.Keypad1))game.Act(Command.Skill1);
            else if(Input.GetKeyDown(KeyCode.Alpha2)||Input.GetKeyDown(KeyCode.Keypad2))game.Act(Command.Skill2);
            else if(Input.GetKeyDown(KeyCode.Alpha3)||Input.GetKeyDown(KeyCode.Keypad3))game.Act(Command.Skill3);
            else if(Input.GetKeyDown(KeyCode.R)&&game.mode==Mode.Pause)game.Act(Command.Restart);
            if(previous&&game.mode==Mode.Live&&Mathf.Abs(Input.mouseScrollDelta.y)>.001f)
                game.Act(Input.mouseScrollDelta.y>0?Command.PrevWeapon:Command.NextWeapon);
            if(Input.GetKeyDown(KeyCode.M))game.Act(Command.Sound);
            if(Input.GetKeyDown(KeyCode.F11)&&!Application.isEditor)Screen.fullScreen=!Screen.fullScreen;
            if(!previous&&game.mode!=Mode.Live){
                bool pressed=Input.GetMouseButtonDown(0);
                hud.MousePosition();
                if(!hud.Sliders(game,pressed,Input.GetMouseButton(0),Math.Sign(Input.mouseScrollDelta.y))&&pressed)
                    game.Act(hud.HitTest(game));
            }
            if(game.quit){
#if UNITY_EDITOR
                UnityEditor.EditorApplication.isPlaying=false;
#else
                Application.Quit();
#endif
                return;
            }
            SyncMouse();
            if(!Input.GetMouseButton(0))ignoreFire=false;
            Controls keys=new Controls();
            if(game.mode==Mode.Live&&previous){
                keys.right=(Input.GetKey(KeyCode.D)?1:0)-(Input.GetKey(KeyCode.A)?1:0);
                keys.forward=(Input.GetKey(KeyCode.W)?1:0)-(Input.GetKey(KeyCode.S)?1:0);
                keys.turn=Input.GetAxisRaw("Mouse X")*10*CameraControls.RadiansPerCount;
                keys.look=Input.GetAxisRaw("Mouse Y")*10*CameraControls.RadiansPerCount;
                keys.shooting=!ignoreFire&&(Input.GetMouseButtonDown(0)||Input.GetMouseButton(0));
                keys.zoom=Input.GetMouseButton(1);
                keys.reload=Input.GetKeyDown(KeyCode.R);
                keys.dash=Input.GetKeyDown(KeyCode.LeftShift)||Input.GetKeyDown(KeyCode.RightShift);
                keys.jump=Input.GetKeyDown(KeyCode.Space);
            }
            game.Tick(Time.deltaTime,keys);
            SyncMouse(); DrawWorld();
        }
        void DrawWorld()
        {
            Pose cam=game.Camera;
            transform.SetPositionAndRotation(MesaMeshes.To(cam.p),MesaMeshes.Rotation(cam));
            view.fieldOfView=game.Fov;
            View.Build(game,parts);
            for(int i=0;i<parts.Count;i++){
                Piece part=parts[i];
                if(i==pool.Count){
                    GameObject instance=new GameObject("Dynamic mesh "+i);
                    instance.transform.SetParent(dynamicRoot,false);
                    pool.Add(instance.AddComponent<MeshFilter>());
                    instance.AddComponent<MeshRenderer>().sharedMaterial=palette;
                }
                MeshFilter filter=pool[i];
                if(i>=activeCount)filter.gameObject.SetActive(true);
                filter.sharedMesh=MesaMeshes.For(part.model);
                Transform t=filter.transform;
                t.SetPositionAndRotation(MesaMeshes.To(part.pose.p),MesaMeshes.Rotation(part.pose));
                t.localScale=MesaMeshes.To(part.size);
            }
            for(int i=parts.Count;i<activeCount;i++)pool[i].gameObject.SetActive(false);
            activeCount=parts.Count;
        }
        void OnGUI()
        {
            if(game!=null&&Event.current.type==EventType.Repaint)hud.Draw(game);
        }
    }

    sealed class UnityHud : Hud
    {
        readonly Font font;
        GUIStyle style;
        bool testing;
        public Command HitTest(Game g)
        {
            // Evaluate button bounds at this input's position, not the
            // previous OnGUI repaint. No GUI operations are legal in Update.
            testing=true;
            try{Paint(g);return hover;}
            finally{testing=false;}
        }
        public UnityHud()
        {
            font=Font.CreateDynamicFontFromOSFont(new[]{"Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans CJK SC","SimHei","Arial"},20);
        }
        public void Dispose(){if(font!=null)UnityEngine.Object.Destroy(font);}
        public void MousePosition()
        {
            float factor=Mathf.Max(.001f,Mathf.Min(Screen.width/1280f,Screen.height/720f));
            mx=640+(Input.mousePosition.x-Screen.width*.5f)/factor;
            my=360+(Screen.height*.5f-Input.mousePosition.y)/factor;
        }
        public void Draw(Game game)
        {
            if(style==null){
                style=new GUIStyle(GUI.skin.label);
                style.normal.textColor=Color.white;
                if(font!=null)style.font=font;
                style.padding=new RectOffset(0,0,0,0);style.wordWrap=false;
            }
            Matrix4x4 saved=GUI.matrix;
            Color savedColor=GUI.color;
            float scale=Mathf.Min(Screen.width/1280f,Screen.height/720f);
            if(scale<=0)return;
            width=Screen.width/scale;height=Screen.height/scale;
            MousePosition();
            GUI.matrix=Matrix4x4.TRS(new Vector3((Screen.width-scale*1280)/2,(Screen.height-scale*720)/2,0),Quaternion.identity,Vector3.one*scale);
            Paint(game); GUI.matrix=saved;GUI.color=savedColor;
        }
        static Color ColorOf(int rgb,float a)
        {return new Color((rgb>>16)/255f,((rgb>>8)&255)/255f,(rgb&255)/255f,a);}
        public override void Rect(float x,float y,float w,float h,int c,float alpha)
        {
            if(testing||w<=0||h<=0)return;
            GUI.color=ColorOf(c,alpha);GUI.DrawTexture(new UnityEngine.Rect(x,y,w,h),Texture2D.whiteTexture);
        }
        public override void Text(string s,float x,float y,int px,int color,int anchor,bool bold,float alpha)
        {
            if(testing)return;
            style.fontSize=px;style.fontStyle=bold?FontStyle.Bold:FontStyle.Normal;
            style.alignment=anchor==0?TextAnchor.MiddleCenter:anchor<0?TextAnchor.MiddleLeft:TextAnchor.MiddleRight;
            GUI.color=ColorOf(color,alpha);
            GUI.Label(new UnityEngine.Rect(x-(anchor+1)*700,y-px,1400,2*px),s,style);
        }
        public override void Line(float x,float y,float x2,float y2,float thickness,int c,float alpha)
        {
            if(testing)return;
            var before=GUI.matrix;
            GUIUtility.RotateAroundPivot(Mathf.Atan2(y2-y,x2-x)*Mathf.Rad2Deg,new Vector2(x,y));
            Rect(x,y-thickness*.5f,Mathf.Sqrt((x2-x)*(x2-x)+(y2-y)*(y2-y)),thickness,c,alpha);
            GUI.matrix=before;
        }
    }
}
#endif
