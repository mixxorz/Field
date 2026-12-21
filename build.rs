// SPDX-License-Identifier: GPL-3.0-or-later
fn main() {
    println!("cargo:rerun-if-changed=icons/Field.ico");
    #[cfg(windows)]
    winresource::WindowsResource::new()
        .set_icon("icons/Field.ico")
        .set("ProductName", "Field")
        .set("FileDescription", "Field")
        .compile()
        .unwrap();
}
