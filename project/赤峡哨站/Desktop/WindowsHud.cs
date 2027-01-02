using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Drawing.Drawing2D;
using System.Drawing.Text;

namespace RedMesa.Desktop
{
    sealed class WindowsHud : Hud, IDisposable
    {
        public Bitmap bitmap;
        Graphics surface;
        readonly Dictionary<int,Font> fonts=new Dictionary<int,Font>();
        readonly SolidBrush brush=new SolidBrush(Color.White);
        readonly Pen pen=new Pen(Color.White,1);
        readonly StringFormat format=new StringFormat(StringFormat.GenericTypographic);
        float factor;
        public WindowsHud(int w,int h)
        {
            bitmap=new Bitmap(w,h,PixelFormat.Format32bppPArgb);
            factor=Math.Min(w/1280f,h/720f);width=w/factor;height=h/factor;
            surface=Graphics.FromImage(bitmap);
            surface.SmoothingMode=SmoothingMode.AntiAlias;
            surface.TextRenderingHint=TextRenderingHint.AntiAliasGridFit;
            surface.TranslateTransform(w*.5f,h*.5f);surface.ScaleTransform(factor,factor);surface.TranslateTransform(-640,-360);
            format.LineAlignment=StringAlignment.Center;
            format.FormatFlags|=StringFormatFlags.NoWrap;
        }
        public void Render(Game g,float x,float y)
        {
            mx=(x-bitmap.Width*.5f)/factor+640; my=(y-bitmap.Height*.5f)/factor+360;
            surface.Clear(Color.Transparent);
            Paint(g);
        }
        static Color ColorOf(int rgb,float alpha)
        { return Color.FromArgb((int)(255*M.Clamp(alpha)),(rgb>>16)&255,(rgb>>8)&255,rgb&255); }
        public override void Rect(float x,float y,float w,float h,int c,float alpha)
        {
            if(w<=0||h<=0||alpha<=0)return;
            brush.Color=ColorOf(c,alpha);
            surface.SmoothingMode=SmoothingMode.None;
            surface.FillRectangle(brush,x,y,w,h);
            surface.SmoothingMode=SmoothingMode.AntiAlias;
        }
        public override void Text(string s,float x,float y,int px,int color,int anchor,bool bold,float alpha)
        {
            int id=bold?px:-px;
            Font font;
            if(!fonts.TryGetValue(id,out font)){
                font=new Font("Microsoft YaHei UI",px,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);
                fonts.Add(id,font);
            }
            format.Alignment=anchor<0?StringAlignment.Near:anchor>0?StringAlignment.Far:StringAlignment.Center;
            brush.Color=ColorOf(color,alpha);
            surface.DrawString(s,font,brush,new PointF(x,y),format);
        }
        public override void Line(float x,float y,float x2,float y2,float thickness,int c,float alpha)
        {
            pen.Color=ColorOf(c,alpha);pen.Width=thickness;surface.DrawLine(pen,x,y,x2,y2);
        }
        public void Dispose()
        {
            surface.Dispose();bitmap.Dispose();format.Dispose();brush.Dispose();pen.Dispose();
            foreach(var font in fonts.Values)font.Dispose();
        }
    }
}
