using System;
using System.IO;
namespace DragonCodexBoot {
 internal static class Scene {
  public static readonly string[] Names={"aurora","dragon","warp","neon"};
  public static readonly string[] Titles={"极光星海","龙娘","星际穿越","赛博朋克"};
  public static string Asset(int i){return Path.Combine(App.Root,"media",(i==1?"startup":Names[i])+".mp4");}
  public static int Pick(int[] pool){
   byte[] a=new byte[1];
   using(var rng=System.Security.Cryptography.RandomNumberGenerator.Create()){
    do{rng.GetBytes(a);}while(a[0]>=256-256%pool.Length);
   }
   return pool[a[0]%pool.Length];
  }
 }
}
